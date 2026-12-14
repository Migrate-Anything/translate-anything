Gem::Specification.new do |s|
  s.name        = "tiny_calc"
  s.version     = "0.1.0"
  s.summary     = "A tiny calculator"
  s.authors     = ["someone"]
  s.files       = Dir["lib/**/*.rb"]
  s.executables = ["tinycalc"]
  s.bindir      = "exe"
  s.add_dependency "rainbow", "~> 3.1"
  s.add_development_dependency "minitest", "~> 5.25"
end
