from fakes import FakeBackend
from rpgtl.cache import MANUAL, TranslationMemory
from rpgtl.translators import Translator


def test_cache_and_skip(tmp_path):
    tm = TranslationMemory(tmp_path / "m.sqlite")
    fb = FakeBackend()
    tr = Translator(fb, tm)
    r = tr.translate_many([("こんにちは", "dialogue"), ("Hello", "dialogue"), ("こんにちは", "dialogue")])
    assert r["Hello"] == "Hello"
    assert fb.calls == 1
    tr2 = Translator(FakeBackend(), tm)
    assert tr2.translate("こんにちは") == r["こんにちは"]
    assert tr2.backend.calls == 0
    tm.put("こんにちは", "Hi there", MANUAL)
    assert Translator(FakeBackend(), tm).translate("こんにちは") == "Hi there"


def test_control_codes_survive_dropped_placeholders():
    tr = Translator(FakeBackend(drop_placeholders=True), None)
    out = tr.translate("\\C[2]アリス\\C[0]は\\V[1]ゴールド手に入れた！")
    assert out.startswith("\\C[2]")
    assert "\\C[0]" in out and "\\V[1]" in out


def test_suffix_message():
    class B(FakeBackend):
        def translate_batch(self, texts, kinds, glossary):
            assert texts == ["{0}は毒にかかった！"]
            return ["{0} was poisoned!"]
    tr = Translator(B(), None)
    assert tr.translate("は毒にかかった！", "suffix") == " was poisoned!"


def test_glossary():
    tr = Translator(FakeBackend(), None, glossary={"アリス": "Alice"})
    assert tr.translate("アリス", "name") == "Alice"
