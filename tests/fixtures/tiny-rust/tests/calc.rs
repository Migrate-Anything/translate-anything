use pretty_assertions::assert_eq;
use tiny_calc::{show, sum};

// a line that looks like an import but is text:
const NOTE: &str = "use not_a_crate::thing;";

#[test]
fn sums_a_list() {
    assert_eq!(sum("1,2,3"), Ok(6));
    assert_eq!(show(-42), "-42");
}

#[test]
fn bad_number_is_an_error() {
    assert!(sum("1,x").is_err());
    assert!(!NOTE.is_empty());
}
