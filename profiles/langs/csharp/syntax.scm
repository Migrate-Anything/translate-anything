; C#, read by tree-sitter (tak/core/syntax.py names the capture words).

; usings: `using A.B;`, `global using A.B;`, an alias `using X = A.B;` -> A.B (a generic one `X = A.B<T>` -> A.B)
((using_directive [(identifier) (qualified_name) (generic_name)] @import.name .) @import
 (#not-match? @import "^(global\\s+)?using\\s+static\\b")
 (#match? @import.name "^[\\w.]+(<|$)")
 (#set! name "^([\\w.]+)"))
; `using static A.B.C;` names the class C: the name is its namespace A.B
((using_directive (qualified_name qualifier: (_) @import.name name: (identifier)) .) @import
 (#match? @import "^(global\\s+)?using\\s+static\\b")
 (#match? @import.name "^[\\w.]+$"))

; the file's own namespaces: a block one and a file-scoped one
(namespace_declaration name: (_) @package)
(file_scoped_namespace_declaration name: (_) @package)

; names other code uses: public, protected or internal methods, fields, properties, events and delegates (not an
; operator or a constructor: its class is the name); every class, struct, interface, enum and record
((method_declaration (modifier) @_v name: (identifier) @decl.symbol) (#any-of? @_v "public" "protected" "internal"))
((field_declaration (modifier) @_v (variable_declaration (variable_declarator name: (identifier) @decl.symbol)))
 (#any-of? @_v "public" "protected" "internal"))
((property_declaration (modifier) @_v name: (identifier) @decl.symbol) (#any-of? @_v "public" "protected" "internal"))
((event_field_declaration (modifier) @_v (variable_declaration (variable_declarator name: (identifier) @decl.symbol)))
 (#any-of? @_v "public" "protected" "internal"))
((event_declaration (modifier) @_v name: (identifier) @decl.symbol) (#any-of? @_v "public" "protected" "internal"))
((delegate_declaration (modifier) @_v name: (identifier) @decl.symbol) (#any-of? @_v "public" "protected" "internal"))
(class_declaration name: (identifier) @decl.type)
(struct_declaration name: (identifier) @decl.type)
(interface_declaration name: (identifier) @decl.type)
(enum_declaration name: (identifier) @decl.type)
(record_declaration name: (identifier) @decl.type)

(class_declaration name: (identifier) @scope.name) @scope
(struct_declaration name: (identifier) @scope.name) @scope
(interface_declaration name: (identifier) @scope.name) @scope
(enum_declaration name: (identifier) @scope.name) @scope
(record_declaration name: (identifier) @scope.name) @scope

; test cases: a method marked [Fact], [Theory] (xUnit), [Test], [TestCase] (NUnit), [TestMethod],
; [DataTestMethod] (MSTest), in the first attribute of one of its attribute lists
((method_declaration (attribute_list)+ @_a name: (identifier) @test.name) @test
 (#any-match? @_a "^\\[(Fact|Theory|Test|TestMethod|DataTestMethod|TestCase)\\b"))

((method_declaration (modifier) @_s name: (identifier) @_n) @main (#eq? @_n "Main") (#eq? @_s "static"))

; items (the target side): types, their methods and constructors (a constructor is a fn named after its class),
; fields, properties and events (a const field is a const), an enum's members
(class_declaration name: (identifier) @name) @item.type
(struct_declaration name: (identifier) @name) @item.type
(interface_declaration name: (identifier) @name) @item.type
(enum_declaration name: (identifier) @name) @item.type
(record_declaration name: (identifier) @name) @item.type
(delegate_declaration name: (identifier) @name) @item.type
(declaration_list [
   (method_declaration name: (identifier) @name body: (_)? @body) @item.fn
   (constructor_declaration name: (identifier) @name body: (_)? @body) @item.fn
   (property_declaration name: (identifier) @name) @item.field
   (event_declaration name: (identifier) @name) @item.field
   (event_field_declaration (variable_declaration (variable_declarator name: (identifier) @name))) @item.field
 ])
((field_declaration (modifier)* @_m (variable_declaration (variable_declarator name: (identifier) @name))) @item.field
 (#not-match? @_m "^const$"))
((field_declaration (modifier) @_m (variable_declaration (variable_declarator name: (identifier) @name))) @item.const
 (#eq? @_m "const"))
(enum_member_declaration name: (identifier) @name) @item.variant
