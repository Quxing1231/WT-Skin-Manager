//! A one-function DLL around the `lztans` crate (MIT OR Apache-2.0), for Python's ctypes.

/// Decodes `packed` into exactly `out_len` bytes at `out`. Returns 0, or 1 when the stream is bad.
///
/// # Safety
/// `packed` must be readable for `packed_len` bytes and `out` writable for `out_len` bytes.
#[no_mangle]
pub unsafe extern "C" fn untans(packed: *const u8, packed_len: usize, out: *mut u8, out_len: usize) -> i32 {
    let (p, o) = unsafe { (std::slice::from_raw_parts(packed, packed_len), std::slice::from_raw_parts_mut(out, out_len)) };
    match lztans::decode(p, o) {
        Ok(_) => 0,
        Err(_) => 1,
    }
}
