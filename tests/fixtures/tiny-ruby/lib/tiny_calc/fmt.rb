require "rainbow"

module TinyCalc
  module Fmt
    def self.total(x) = Rainbow(x.to_s).green.to_s.gsub(/\e\[\d+m/, "")
  end
end
