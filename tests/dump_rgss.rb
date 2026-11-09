# Loads RGSS data and prints the strings tests care about, as JSON.
#   ruby dump_rgss.rb <file>
require 'json'
class Table; def self._load(s); allocate; end; end
class Color; def self._load(s); allocate; end; end
module RPG; end
def const(path)
  path.split('::').inject(Object) do |m, n|
    m.const_defined?(n, false) ? m.const_get(n, false) : m.const_set(n, Class.new)
  end
end
%w[RPG::EventCommand RPG::Event RPG::Event::Page RPG::Map RPG::CommonEvent RPG::Actor RPG::Item
   RPG::State RPG::Troop RPG::Troop::Page RPG::System RPG::System::Terms RPG::System::Words].each { |c| const(c) }
def plain(o)
  case o
  when Array then o.map { |x| plain(x) }
  when Hash then o.map { |k, v| [plain(k), plain(v)] }
  when String then o.force_encoding('UTF-8')
  when Numeric, true, false, nil then o
  else
    h = { 'class' => o.class.name }
    o.instance_variables.each { |iv| h[iv.to_s] = plain(o.instance_variable_get(iv)) }
    h
  end
end
puts JSON.generate(plain(Marshal.load(File.binread(ARGV[0]))))
