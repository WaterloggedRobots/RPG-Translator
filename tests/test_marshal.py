import subprocess

from conftest import make_rgss_game, needs_ruby
from rpgtl.engines import rmarshal as rm

RUBY_STRESS = r'''
S = Struct.new(:a, :b)
s = "shared"
obj = [nil, true, false, 0, 1, -1, 122, 123, -123, -124, 255, 256, -256, 65536, 2**30 - 1, -2**30,
       2**31, -2**40, 2**70, 1.5, -0.25, 1.0e20, :sym, :sym, "日本語", "bin".b, s, s,
       {1 => "a", "k" => [s]}, Hash.new(5).merge!(1 => 2), /ab+c/i, S.new(1, "x"), [], {},
       "x" * 300, (1..200).to_a]
STDOUT.binmode
STDOUT.write(Marshal.dump(obj))
'''


@needs_ruby
def test_roundtrip_stress():
    data = subprocess.run(["ruby", "-e", RUBY_STRESS], check=True, capture_output=True).stdout
    obj = rm.loads(data)
    assert obj[24].text == "日本語"
    assert obj[26] is obj[27]  # shared reference kept
    out = rm.dumps(obj)
    assert out == data
    back = subprocess.run(["ruby", "-e",
                           "S = Struct.new(:a, :b); o = Marshal.load(STDIN.binmode.read); "
                           "puts o[26].equal?(o[27]); puts o[18]; puts o[24]; p o[19]"],
                          input=out, check=True, capture_output=True).stdout.decode()
    assert back.split() == ["true", str(2 ** 70), "日本語", "1.5"]


@needs_ruby
def test_roundtrip_rgss_files_byte_identical(tmp_path):
    for ver in ("vxace", "vx", "xp"):
        game = make_rgss_game(tmp_path / ver, ver)
        for f in (game / "Data").iterdir():
            raw = f.read_bytes()
            assert rm.dumps(rm.loads(raw)) == raw, f
