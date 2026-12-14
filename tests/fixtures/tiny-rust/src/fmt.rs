/// Writes a total as text, without going through `format!`.
pub fn show(total: i64) -> String {
    let mut buf = itoa::Buffer::new();
    buf.format(total).to_owned()
}
