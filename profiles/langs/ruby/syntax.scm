; Ruby, read by tree-sitter (tak/core/syntax.py names the capture words).

; imports: require / require_relative / load 'x' (with or without parentheses), autoload :X, 'x'; a quoted string
; only (an interpolated one keeps its #{...}), never a call on an object (Kernel.require)
((call !receiver method: (identifier) @_m arguments: (argument_list . (string) @import.name)) @import
 (#any-of? @_m "require" "require_relative" "load") (#match? @import.name "^['\"]"))
((call !receiver method: (identifier) @_m arguments: (argument_list . (simple_symbol) . (string) @import.name)) @import
 (#eq? @_m "autoload") (#match? @import.name "^['\"]"))

; names other code uses. symbols: methods (def x, def self.x; at any depth, as Ruby has no private keyword on the
; def itself) and ALL_CAPS constants; types: classes and modules (the last name of A::B)
(method name: [(identifier) (constant) (setter)] @decl.symbol)
(singleton_method name: [(identifier) (constant) (setter)] @decl.symbol)
((assignment left: (constant) @decl.symbol) (#match? @decl.symbol "^[A-Z][A-Z0-9_]*$"))
(class name: (constant) @decl.type)
(class name: (scope_resolution name: (constant) @decl.type))
(module name: (constant) @decl.type)
(module name: (scope_resolution name: (constant) @decl.type))

; class-like bodies: a member's parent (the last name of A::B)
(class name: (constant) @scope.name) @scope
(class name: (scope_resolution name: (constant) @scope.name)) @scope
(module name: (constant) @scope.name) @scope
(module name: (scope_resolution name: (constant) @scope.name)) @scope

; test cases: minitest's def test_x, and it / specify / test / scenario 'name' (RSpec, test-unit, Capybara)
((method name: (identifier) @test.name) @test (#match? @test.name "^test_\\w+[?!]?$"))
((call !receiver method: (identifier) @_m arguments: (argument_list . (string) @test.name)) @test
 (#any-of? @_m "it" "specify" "test" "scenario") (#match? @test.name "^['\"]"))

; items (the target side). A method's body is a body_statement (none when it is empty); a def x = expr has the
; expression
(method name: [(identifier) (constant) (setter)] @name body: (_)? @body) @item.fn
(singleton_method name: [(identifier) (constant) (setter)] @name body: (_)? @body) @item.fn
(class name: (constant) @name) @item.type
(class name: (scope_resolution name: (constant) @name)) @item.type
(module name: (constant) @name) @item.module
(module name: (scope_resolution name: (constant) @name)) @item.module
(assignment left: (constant) @name) @item.const
