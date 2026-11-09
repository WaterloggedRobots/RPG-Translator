# Builds a small fake RPG Maker game with real Ruby Marshal data.
#   ruby make_rgss_game.rb <dir> <vxace|vx|xp>
require 'fileutils'

class Table
  def initialize(x, y = 1, z = 1); @x, @y, @z = x, y, z; @data = Array.new(x * y * z, 7); end
  def _dump(_l); [3, @x, @y, @z, @x * @y * @z].pack('l5') + @data.pack('s*'); end
  def self._load(s); t = allocate; t.instance_variable_set(:@raw, s); t; end
end
class Color
  def initialize(*a); @a = a; end
  def _dump(_l); @a.pack('d4'); end
  def self._load(s); c = allocate; c.instance_variable_set(:@raw, s); c; end
end

module RPG
  class EventCommand
    attr_accessor :code, :indent, :parameters
    def initialize(code = 0, indent = 0, parameters = []); @code, @indent, @parameters = code, indent, parameters; end
  end
  class Event
    class Page; attr_accessor :list; def initialize(list); @list = list; @graphic = nil; end; end
    attr_accessor :id, :name, :pages
    def initialize(id, name, pages); @id, @name, @pages, @x, @y = id, name, pages, 1, 2; end
  end
  class Map
    attr_accessor :display_name, :events, :data
    def initialize; @display_name = ''; @events = {}; @data = Table.new(4, 4, 3); end
  end
  class CommonEvent; attr_accessor :id, :name, :list; def initialize(i, n, l); @id, @name, @list = i, n, l; end; end
  class Actor; attr_accessor :name, :nickname, :description; end
  class Item; attr_accessor :name, :description, :note; end
  class State; attr_accessor :name, :message1, :message2; end
  class Troop
    class Page; attr_accessor :list; def initialize(l); @list = l; end; end
    attr_accessor :name, :pages
  end
  class System
    class Terms; attr_accessor :basic, :params, :etypes, :commands; end
    class Words; attr_accessor :gold, :hp, :attack; end
    attr_accessor :game_title, :currency_unit, :elements, :terms, :words, :window_tone
  end
end

dir, ver = ARGV[0], ARGV[1] || 'vxace'
ext = { 'vxace' => 'rvdata2', 'vx' => 'rvdata', 'xp' => 'rxdata' }[ver]
data = File.join(dir, 'Data')
FileUtils.mkdir_p(data)
def save(path, obj); File.binwrite(path, Marshal.dump(obj)); end
C = RPG::EventCommand

face = ver == 'xp' ? nil : 'Actor1'
msg = if ver == 'xp'
  [C.new(101, 0, ["\\C[2]アリス\\C[0]「こんにちは！今日は"]), C.new(401, 0, ['いい天気ですね。」'])]
else
  [C.new(101, 0, [face, 0, 0, 2]), C.new(401, 0, ["\\C[2]アリス\\C[0]「こんにちは！今日は"]), C.new(401, 0, ['いい天気ですね。」'])]
end
shared = 'はい'
choices = [C.new(102, 0, [[shared, 'いいえ'], 2]), C.new(402, 0, [0, shared]), C.new(401, 1, ['よかった。']),
           C.new(0, 1, []), C.new(402, 0, [1, 'いいえ']), C.new(0, 1, []), C.new(404, 0, [])]
script = [C.new(355, 0, ['$game_variables[1] = "日本語"']), C.new(108, 0, ['コメント'])]
list = msg + choices + script + [C.new(320, 0, [1, 'ボブ']), C.new(0, 0, [])]
map = RPG::Map.new
map.display_name = 'はじまりの村'
map.events[1] = RPG::Event.new(1, 'EV001', [RPG::Event::Page.new(list)])
map.events[2] = RPG::Event.new(2, 'EV002', [RPG::Event::Page.new([C.new(0, 0, [])])])
save(File.join(data, "Map001.#{ext}"), map)

ce = RPG::CommonEvent.new(1, '共通', [C.new(105, 0, [2, false]), C.new(405, 0, ['むかしむかし、']), C.new(405, 0, ['ある所に。']), C.new(0, 0, [])])
save(File.join(data, "CommonEvents.#{ext}"), [nil, ce])

a = RPG::Actor.new; a.name = 'アリス'; a.nickname = '勇者'; a.description = "村の娘。\n元気。"
save(File.join(data, "Actors.#{ext}"), [nil, a])
it = RPG::Item.new; it.name = 'ポーション'; it.description = 'HPを回復する。'; it.note = '<メモ>'
save(File.join(data, "Items.#{ext}"), [nil, it])
st = RPG::State.new; st.name = '毒'; st.message1 = 'は毒にかかった！'; st.message2 = 'は毒にかかった！'
save(File.join(data, "States.#{ext}"), [nil, st])

sys = RPG::System.new
sys.game_title = 'テストゲーム'; sys.currency_unit = 'G'; sys.elements = ['', '炎', '氷']
if ver == 'xp'
  w = RPG::System::Words.new; w.gold = 'ゴールド'; w.hp = 'HP'; w.attack = '攻撃'; sys.words = w
else
  t = RPG::System::Terms.new; t.basic = ['レベル', 'Lv']; t.params = ['最大HP']; t.etypes = ['武器']; t.commands = ['戦う', '逃げる']; sys.terms = t
end
sys.window_tone = Color.new(1.5, -2.0, 0.0, 255.0)
save(File.join(data, "System.#{ext}"), sys)
save(File.join(data, "Scripts.#{ext}"), [[1, 'Main', 'x9c'.b]])
save(File.join(data, "MapInfos.#{ext}"), { 1 => 'マップ' })
