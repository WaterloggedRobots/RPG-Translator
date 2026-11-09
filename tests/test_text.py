from rpgtl.text import (display_width, has_japanese, join_japanese_lines, protect,
                        split_speaker, tidy_english, unprotect, wrap)


def test_protect_roundtrip():
    s = "\\C[2]アリス\\C[0]は\\I[64]剣を手に入れた！\\|"
    pre, body, suf, codes = protect(s)
    assert pre == "\\C[2]"
    assert suf == "\\|"
    assert body == "アリス{0}は{1}剣を手に入れた！"
    assert unprotect(pre, body, suf, codes) == s


def test_protect_format_args():
    pre, body, suf, codes = protect("%1は%2を唱えた！")
    assert pre == "%1" and codes == ["%2"]


def test_unprotect_missing_codes_are_kept():
    out = unprotect("", "Alice got it", "", ["\\V[1]"])
    assert "\\V[1]" in out


def test_join_lines():
    assert join_japanese_lines(["今日は", "いい天気。", "「行こう」"]) == "今日はいい天気。\n「行こう」"


def test_speaker():
    assert split_speaker(["【アリス】", "こんにちは"]) == ("【アリス】", ["こんにちは"])
    assert split_speaker(["アリス", "「こんにちは」"]) == ("アリス", ["「こんにちは」"])
    assert split_speaker(["こんにちは。", "元気？"])[0] is None


def test_wrap_respects_width_and_codes():
    text = "\\C[2]Alice\\C[0] says hello to everyone in the village of Greenhill today."
    lines = wrap(text, 20)
    assert all(display_width(l) <= 20 for l in lines)
    assert "".join(lines).replace(" ", "") == text.replace(" ", "")


def test_wrap_hard_newlines():
    assert wrap("one\ntwo", 40) == ["one", "two"]


def test_tidy():
    assert tidy_english("「Hello！」") == '"Hello!"'
    assert not has_japanese("Hello")
