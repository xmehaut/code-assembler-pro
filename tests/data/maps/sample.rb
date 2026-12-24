require "set"
KEPT1 = 1
module Kept2
  # Kept3 is a point.
  class Kept3 < Base
    attr_reader :kept4
    def initialize(x, y = 2)
      # hidden
      @x = hidden(x)
    end

    def self.kept5(x) = hidden(x)

    def kept14(x) = { a: hidden(x) }

    def kept6; hidden; end

    def kept7
      yield hidden
    rescue Error => e
      hidden
    ensure
      hidden
    end

    def kept8?(a, *b, c: 1, &d) hidden(a) end

    def kept9
    end

    private def kept10(x)
      hidden(x)
    end

    kept11 = ->(x) { hidden(x) }
    kept12 = ->(x) do
      hidden(x)
    end

    class << self
      def kept13
        hidden
      end
    end
  end
end
