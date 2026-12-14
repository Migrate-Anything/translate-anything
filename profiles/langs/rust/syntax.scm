; Rust, read by tree-sitter (tak/core/syntax.py names the capture words). Macro bodies (macro_rules!, a macro's
; arguments) are token trees: what is inside them is not read.
; imports: `use a::b::c` names the crate or module `a` (the first part of the path, as Cargo names a crate);
; `extern crate a`; `mod a;` (a file of the crate beside the one that says it: form "r"). The first part is found
; down to 8 parts deep.
(use_declaration argument: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name)])])])])])])])]) @import
(use_declaration argument: (scoped_use_list path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name)])])])])])])])])) @import
(use_declaration argument: (use_as_clause path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name)])])])])])])])])) @import
(use_declaration argument: (use_wildcard [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name) (scoped_identifier path: [(identifier) @import.name (crate) @import.name (self) @import.name (super) @import.name (scoped_identifier !path name: (identifier) @import.name)])])])])])])])])) @import
(extern_crate_declaration name: (identifier) @import.name) @import
((mod_item !body name: (identifier) @import.name) @import (#set! form "r"))

; names other crates can use: `pub` (any `pub(...)`) functions, constants and statics; `pub` types, traits and modules
((function_item (visibility_modifier) @_v name: (identifier) @decl.symbol) (#match? @_v "^pub"))
((function_signature_item (visibility_modifier) @_v name: (identifier) @decl.symbol) (#match? @_v "^pub"))
((const_item (visibility_modifier) @_v name: (identifier) @decl.symbol) (#match? @_v "^pub"))
((static_item (visibility_modifier) @_v name: (identifier) @decl.symbol) (#match? @_v "^pub"))
(([(struct_item (visibility_modifier) @_v name: (type_identifier) @decl.type)
   (enum_item (visibility_modifier) @_v name: (type_identifier) @decl.type)
   (union_item (visibility_modifier) @_v name: (type_identifier) @decl.type)
   (trait_item (visibility_modifier) @_v name: (type_identifier) @decl.type)
   (type_item (visibility_modifier) @_v name: (type_identifier) @decl.type)
   (mod_item (visibility_modifier) @_v name: (identifier) @decl.type)]) (#match? @_v "^pub"))

; what an item belongs to (as rustdoc says): an impl's items to its type, a trait's to the trait, fields to their
; struct or union, variants to their enum, a variant's fields to the variant
(impl_item type: [
   (type_identifier) @scope.name
   (generic_type type: (type_identifier) @scope.name)
   (scoped_type_identifier name: (type_identifier) @scope.name)
   (generic_type type: (scoped_type_identifier name: (type_identifier) @scope.name))
 ]) @scope
(trait_item name: (type_identifier) @scope.name) @scope
(struct_item name: (type_identifier) @scope.name) @scope
(union_item name: (type_identifier) @scope.name) @scope
(enum_item name: (type_identifier) @scope.name) @scope
(enum_variant name: (identifier) @scope.name) @scope

; test cases: a function with #[test] or #[rstest] (also #[tokio::test], ...), other attributes between
(((attribute_item (attribute [(identifier) @_a (scoped_identifier name: (identifier) @_a)])) .
  (attribute_item)* . (function_item name: (identifier) @test.name) @test) (#any-of? @_a "test" "rstest"))

; items (the target side): those of a module or a file, of an impl, of a trait (not a function's own inner items)
(source_file (function_item name: (identifier) @name body: (block) @body) @item.fn)
(declaration_list (function_item name: (identifier) @name body: (block) @body) @item.fn)
(declaration_list (function_signature_item name: (identifier) @name) @item.fn)
(struct_item name: (type_identifier) @name) @item.type
(enum_item name: (type_identifier) @name) @item.type
(union_item name: (type_identifier) @name) @item.type
(trait_item name: (type_identifier) @name) @item.type
(source_file (type_item name: (type_identifier) @name) @item.type)
(declaration_list (type_item name: (type_identifier) @name) @item.type)
(declaration_list (associated_type name: (type_identifier) @name) @item.type)
(source_file (const_item name: (identifier) @name) @item.const)
(declaration_list (const_item name: (identifier) @name) @item.const)
(source_file (static_item name: (identifier) @name) @item.const)
(declaration_list (static_item name: (identifier) @name) @item.const)
(field_declaration name: (field_identifier) @name) @item.field
(enum_variant name: (identifier) @name) @item.variant
(mod_item name: (identifier) @name) @item.module
(macro_definition name: (identifier) @name) @item.macro

; a program's entry function
((source_file (function_item name: (identifier) @_n) @main) (#eq? @_n "main"))
