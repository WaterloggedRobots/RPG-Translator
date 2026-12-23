import json
import shutil
from pathlib import Path

import pytest

from conftest import make_rgss_game, needs_ruby, ruby_dump
from fakes import FakeBackend
from rpgtl.engines import rgssad
from rpgtl.project import Project
from rpgtl.text import display_width
from rpgtl.translators import DummyBackend, Translator

WRAP = {"mv": [54, 42], "mz": [58, 46], "vxace": [30, 24], "vx": [30, 24], "xp": [30, 30],
        "lines_per_page": 4}


def texts(cmds, code):
    return [c["@parameters"][0] for c in cmds if c["@code"] == code]


def snapshot(d: Path):
    return {p.relative_to(d): p.read_bytes() for p in d.rglob("*") if p.is_file()}


@needs_ruby
@pytest.mark.parametrize("ver,ext", [("vxace", "rvdata2"), ("vx", "rvdata"), ("xp", "rxdata")])
def test_rgss_translate_and_restore(tmp_path, ver, ext):
    game = make_rgss_game(tmp_path / "game", ver)
    before = snapshot(game)
    proj = Project(game, WRAP)
    assert proj.engine.name == ver
    found = proj.collect()
    assert "ボブ" in found and "はい" in found
    assert "日本語" not in "".join(found)          # script call untouched
    assert "コメント" not in found and "共通" not in found and "EV001" not in found
    assert found["は毒にかかった！"] == "suffix"

    res = proj.translate(Translator(FakeBackend(), None))
    assert res["files"] >= 5
    data = game / "Data"

    m = ruby_dump(data / f"Map001.{ext}")
    if ver == "vxace":
        assert m["@display_name"].startswith("word")
    cmds = m["@events"][0][1]["@pages"][0]["@list"]
    codes = [c["@code"] for c in cmds]
    # Script call, comment and their text are unchanged.
    assert texts(cmds, 355) == ['$game_variables[1] = "日本語"']
    assert texts(cmds, 108) == ["コメント"]
    # Choices and When branches translated consistently.
    choice = next(c for c in cmds if c["@code"] == 102)["@parameters"][0]
    whens = [c["@parameters"][1] for c in cmds if c["@code"] == 402]
    assert choice == whens and all("word" in x for x in choice)
    # Message lines: wrapped, control codes kept, no Japanese left.
    if ver == "xp":
        lines = [cmds[0]["@parameters"][0]] + texts(cmds[:codes.index(102)], 401)
    else:
        assert cmds[0]["@parameters"][0] == "Actor1"
        lines = texts(cmds[:codes.index(102)], 401)
    joined = "".join(lines)
    assert "\\C[2]" in joined and "\\C[0]" in joined
    assert all(display_width(l) <= 30 for l in lines)
    assert not any("天気" in l for l in lines)
    # Indent of inserted commands matches the branch.
    when_idx = codes.index(402)
    assert cmds[when_idx + 1]["@indent"] == 1
    assert next(c for c in cmds if c["@code"] == 320)["@parameters"][1].startswith("word")

    st = ruby_dump(data / f"States.{ext}")[1]
    assert st["@message1"].startswith(" ")  # follows the name in game
    sysd = ruby_dump(data / f"System.{ext}")
    assert sysd["@elements"][1].startswith("word")
    assert sysd["@currency_unit"] == "G"
    # Untouched files are byte-identical.
    for name in (f"Scripts.{ext}", f"MapInfos.{ext}"):
        assert (data / name).read_bytes() == before[Path("Data") / name]
    items = ruby_dump(data / f"Items.{ext}")[1]
    assert items["@note"] == "<メモ>"

    # Second run reads from the backup, so it is not translating English.
    proj2 = Project(game, WRAP)
    assert set(proj2.collect()) == set(found)

    assert proj2.restore()
    after = {k: v for k, v in snapshot(game).items() if k.parts[0] != "rpgtl"}
    assert after == before


@needs_ruby
@pytest.mark.parametrize("ver,arc,packer", [("vxace", "Game.rgss3a", rgssad.pack_v3),
                                             ("xp", "Game.rgssad", rgssad.pack_v1)])
def test_rgss_archive(tmp_path, ver, arc, packer):
    game = make_rgss_game(tmp_path / "game", ver)
    files = {f"Data/{p.name}": p.read_bytes() for p in (game / "Data").iterdir()}
    files["Graphics/System/Window.png"] = b"\x89PNG fake"
    shutil.rmtree(game / "Data")
    (game / arc).write_bytes(packer(files))
    (game / "Game.exe").write_bytes(b"MZ")
    before = snapshot(game)

    proj = Project(game, WRAP)
    assert proj.engine.name == ver
    assert len(proj.collect()) > 10          # read straight from the archive
    proj.translate(Translator(DummyBackend({}), None))
    assert not (game / arc).exists()
    assert (game / "Graphics/System/Window.png").read_bytes() == b"\x89PNG fake"
    ext = Path(next(iter(files))).suffix
    actors = ruby_dump(game / "Data" / f"Actors{ext}")
    assert actors[1]["@name"] == "EN<アリス>"

    proj = Project(game, WRAP)               # still detected with the archive moved
    assert proj.restore()
    after = {k: v for k, v in snapshot(game).items() if k.parts[0] != "rpgtl"}
    assert after == before


def make_mv_game(root: Path, mz=False) -> Path:
    base = root if mz else root / "www"
    (base / "data").mkdir(parents=True)
    (base / "js").mkdir()
    (base / "js" / ("rmmz_core.js" if mz else "rpg_core.js")).write_text("//")
    d = base / "data"
    msg = [
        {"code": 101, "indent": 0, "parameters": ["Actor1", 0, 0, 2] + (["アリス"] if mz else [])},
        {"code": 401, "indent": 0, "parameters": ["【アリス】"]},
        {"code": 401, "indent": 0, "parameters": ["この村は、とても静かで平和な所です。"]},
        {"code": 401, "indent": 0, "parameters": ["でも最近、森の奥から魔物の声が聞こえるの。"]},
        {"code": 401, "indent": 0, "parameters": ["\\V[1]ゴールドあげるから助けて！"]},
        {"code": 356, "indent": 0, "parameters": ["ShowPicture 村"]},
        {"code": 357, "indent": 0, "parameters": ["Plugin", "cmd", "表示", {"text": "村"}]},
        {"code": 0, "indent": 0, "parameters": []},
    ]
    events = [None, {"id": 1, "name": "村人", "note": "", "pages": [{"list": msg}]}]
    (d / "Map001.json").write_text(json.dumps({"displayName": "村", "events": events,
                                               "data": [0] * 10}, ensure_ascii=False))
    (d / "MapInfos.json").write_text(json.dumps([None, {"id": 1, "name": "村"}], ensure_ascii=False))
    (d / "Items.json").write_text(json.dumps(
        [None, {"id": 1, "name": "薬草", "description": "HPを少し回復する。\n戦闘中も使える。",
                "note": "<タグ>"}], ensure_ascii=False))
    (d / "States.json").write_text(json.dumps(
        [None, {"id": 4, "name": "毒", "message1": "は毒にかかった！", "message2": "%1は毒！",
                "message3": "", "message4": "の毒が消えた！"}], ensure_ascii=False))
    (d / "System.json").write_text(json.dumps(
        {"gameTitle": "テスト", "currencyUnit": "G", "elements": ["", "炎"], "skillTypes": ["", "魔法"],
         "weaponTypes": [""], "armorTypes": [""], "equipTypes": ["", "武器"],
         "terms": {"basic": ["レベル"], "commands": ["戦う", None], "params": ["最大HP"],
                   "messages": {"actorDamage": "%1は %2 のダメージを受けた！"}}},
        ensure_ascii=False))
    (d / "CommonEvents.json").write_text("[null]")
    (d / "Troops.json").write_text("[null]")
    return root


@pytest.mark.parametrize("mz", [False, True])
def test_mvmz(tmp_path, mz):
    game = make_mv_game(tmp_path / "game", mz)
    before = snapshot(game)
    proj = Project(game, WRAP)
    assert proj.engine.name == ("mz" if mz else "mv")
    found = proj.collect()
    assert "【アリス】" in found and found["【アリス】"] == "name"
    assert "ShowPicture 村" not in found and "表示" not in found and "<タグ>" not in found

    tr = Translator(FakeBackend(), None)
    proj.translate(tr)
    d = proj.engine.data_dir()
    mp = json.loads((d / "Map001.json").read_text(encoding="utf-8"))
    lst = mp["events"][1]["pages"][0]["list"]
    codes = [c["code"] for c in lst]
    # Speaker line repeated at the top of each page, pages of 4 lines.
    assert codes.count(101) >= 2
    pages, cur = [], None
    for c in lst:
        if c["code"] == 101:
            cur = []
            pages.append(cur)
        elif c["code"] == 401:
            cur.append(c["parameters"][0])
    for page in pages:
        assert len(page) <= 4
        assert page[0] == tr.translate("【アリス】", "name")
        assert all(display_width(l) <= (46 if mz else 42) for l in page)  # face shown
    assert "\\V[1]" in "".join(sum(pages, []))
    assert lst[codes.index(356)]["parameters"] == ["ShowPicture 村"]
    if mz:
        assert lst[0]["parameters"][4].startswith("word")
    item = json.loads((d / "Items.json").read_text(encoding="utf-8"))[1]
    assert item["note"] == "<タグ>" and len(item["description"].split("\n")) <= 3
    st = json.loads((d / "States.json").read_text(encoding="utf-8"))[1]
    assert st["message1"].startswith(" ") and st["message3"] == ""
    assert "%1" in st["message2"]
    sysd = json.loads((d / "System.json").read_text(encoding="utf-8"))
    assert sysd["terms"]["commands"][1] is None
    assert "%1" in sysd["terms"]["messages"]["actorDamage"]
    assert json.loads((d / "MapInfos.json").read_text(encoding="utf-8"))[1]["name"] == "村"

    # Hand edit, apply, check it wins.
    sj = json.loads(proj.strings_path.read_text(encoding="utf-8"))
    sj["薬草"] = "Healing Herb"
    proj.strings_path.write_text(json.dumps(sj, ensure_ascii=False), encoding="utf-8")
    Project(game, WRAP).apply(None)
    item = json.loads((d / "Items.json").read_text(encoding="utf-8"))[1]
    assert item["name"] == "Healing Herb"

    assert Project(game, WRAP).restore()
    after = {k: v for k, v in snapshot(game).items() if k.parts[0] != "rpgtl"}
    assert after == before
