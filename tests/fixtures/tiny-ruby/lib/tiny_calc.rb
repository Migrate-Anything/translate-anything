# Adds the numbers in a comma-separated list ("1,2,3" -> 6).
require "json"
require_relative "tiny_calc/fmt"

module TinyCalc
  class BadNumber < ArgumentError; end

  def self.sum(list)
    list.split(",").sum do |item|
      Integer(item.strip, 10)
    rescue ArgumentError
      raise BadNumber, "bad number: #{item.inspect}"
    end
  end

  def self.to_json(xs) = JSON.generate(xs)

  def self.show(list) = Fmt.total(sum(list))
end
