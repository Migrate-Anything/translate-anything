; PHP, read by tree-sitter (tak/core/syntax.py names the capture words). The grammar reads the text around <?php ?>
; (a template, a .phpt test's sections) as text, not code.

; imports. `use A\B\C;` names the namespace A\B (C is a class in it); `use A;` and `use \A;` name A; a group
; `use A\B\{C, D}` names A\B; `use function` / `use const` alike; a trait's `use T;` in a class too
(namespace_use_declaration (namespace_use_clause (qualified_name prefix: (namespace_name) @import.name))) @import
(namespace_use_declaration (namespace_use_clause (qualified_name . (name) @import.name))) @import
(namespace_use_declaration (namespace_use_clause . (name) @import.name)) @import
(namespace_use_declaration (namespace_name) @import.name body: (namespace_use_group)) @import
(use_declaration (qualified_name prefix: (namespace_name) @import.name)) @import
(use_declaration (qualified_name . (name) @import.name)) @import
(use_declaration (name) @import.name) @import
; require / include (_once): its string, or the string joined to a path that is not one (`__DIR__ . '/x.php'`,
; `getenv('D') . 'x.inc'` name /x.php, x.inc: form "j", a string joined to a folder the code computes)
((_ [(string) (encapsed_string)] @import.name) @import (#match? @import "^(require|include)(_once)?\\b"))
((_ (parenthesized_expression [(string) (encapsed_string)] @import.name)) @import
 (#match? @import "^(require|include)(_once)?\\b"))
((_ [(binary_expression left: [(string) (encapsed_string)] @import.name)
     (binary_expression left: (binary_expression left: [(string) (encapsed_string)] @import.name))
     (parenthesized_expression (binary_expression left: [(string) (encapsed_string)] @import.name))]) @import
 (#match? @import "^(require|include)(_once)?\\b"))
((_ [(binary_expression left: (_) @_l right: [(string) (encapsed_string)] @import.name)
     (parenthesized_expression (binary_expression left: (_) @_l right: [(string) (encapsed_string)] @import.name))]) @import
 (#match? @import "^(require|include)(_once)?\\b") (#not-match? @_l "^['\"]|\\.\\s*['\"]") (#set! form "j"))
((_ [(binary_expression left: (binary_expression left: (_) @_l right: [(string) (encapsed_string)] @import.name))
     (parenthesized_expression (binary_expression left: (binary_expression left: (_) @_l
       right: [(string) (encapsed_string)] @import.name)))]) @import
 (#match? @import "^(require|include)(_once)?\\b") (#not-match? @_l "^['\"]") (#set! form "j"))

; the namespace a file gives its own code (`namespace A\B;` or `namespace A\B { ... }`)
(namespace_definition name: (namespace_name) @package)

; names other code uses (public only). symbols: functions (at any depth), methods and constants that are not
; private or protected; types: classes, interfaces, traits, enums
(function_definition name: (name) @decl.symbol)
((method_declaration name: (name) @decl.symbol) @_m
 (#not-match? @_m "^(#\\[[^\\n]*\\s*)*(\\w+\\s+)*?(private|protected)\\b"))
((const_declaration (const_element . (name) @decl.symbol)) @_c
 (#not-match? @_c "^(#\\[[^\\n]*\\s*)*(\\w+\\s+)*?(private|protected)\\b"))
(class_declaration name: (name) @decl.type)
(interface_declaration name: (name) @decl.type)
(trait_declaration name: (name) @decl.type)
(enum_declaration name: (name) @decl.type)

; class-like bodies: a member's parent
(class_declaration name: (name) @scope.name) @scope
(interface_declaration name: (name) @scope.name) @scope
(trait_declaration name: (name) @scope.name) @scope
(enum_declaration name: (name) @scope.name) @scope

; test cases (PHPUnit): a `public function test...` method, or a public method marked #[Test]
((method_declaration (visibility_modifier) @_v . name: (name) @test.name) @test
 (#eq? @_v "public") (#match? @test.name "^test"))
((method_declaration attributes: (attribute_list (attribute_group (attribute (name) @_a)))
   (visibility_modifier) @_v . name: (name) @test.name) @test
 (#eq? @_a "Test") (#eq? @_v "public") (#not-match? @test.name "^test"))

; items (the target side)
(function_definition name: (name) @name body: (compound_statement) @body) @item.fn
(method_declaration name: (name) @name body: (compound_statement)? @body) @item.fn
(class_declaration name: (name) @name) @item.type
(interface_declaration name: (name) @name) @item.type
(trait_declaration name: (name) @name) @item.type
(enum_declaration name: (name) @name) @item.type
(enum_case name: (name) @name) @item.variant
(const_element . (name) @name) @item.const
(property_element name: (variable_name (name) @name)) @item.field
(property_promotion_parameter name: (variable_name (name) @name)) @item.field
