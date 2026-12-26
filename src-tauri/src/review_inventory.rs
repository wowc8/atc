//! Restricted inventory wire contract. Never return HTTP headers or arbitrary error bodies.
use std::io::Read;
#[derive(Debug, serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ReviewInventory {
    pub health: serde_json::Value,
    pub schema: String,
    pub tables: serde_json::Value,
    pub projects: Vec<serde_json::Value>,
    pub context: Vec<serde_json::Value>,
    pub activation_allowed: bool,
}
const MAX_BODY: usize = 4 * 1024 * 1024;
const MAX_HEADER: usize = 16384;
pub fn read_http(stream: &mut std::net::TcpStream) -> Result<ReviewInventory, &'static str> {
    struct Budget<'a> {
        stream: &'a mut std::net::TcpStream,
        deadline: std::time::Instant,
    }
    impl Read for Budget<'_> {
        fn read(&mut self, bytes: &mut [u8]) -> std::io::Result<usize> {
            let remaining = self
                .deadline
                .saturating_duration_since(std::time::Instant::now());
            if remaining.is_zero() {
                return Err(std::io::ErrorKind::TimedOut.into());
            }
            self.stream.set_read_timeout(Some(remaining))?;
            self.stream.read(bytes)
        }
    }
    parse(&mut Budget {
        stream,
        deadline: std::time::Instant::now() + std::time::Duration::from_secs(2),
    })
}
pub fn parse(stream: &mut impl Read) -> Result<ReviewInventory, &'static str> {
    let mut header = Vec::new();
    while !header.ends_with(b"\r\n\r\n") {
        if header.len() >= MAX_HEADER {
            return Err("candidate_http_invalid");
        }
        let mut byte = [0];
        stream
            .read_exact(&mut byte)
            .map_err(|_| "candidate_http_invalid")?;
        header.push(byte[0]);
    }
    let header = std::str::from_utf8(&header).map_err(|_| "candidate_http_invalid")?;
    let mut lines = header.split("\r\n");
    let status = lines.next().ok_or("candidate_http_invalid")?;
    if !status.starts_with("HTTP/1.1 200 ") {
        return Err("candidate_http_refused");
    }
    let mut length = None;
    let mut json = false;
    for line in lines.filter(|line| !line.is_empty()) {
        let (name, value) = line.split_once(':').ok_or("candidate_http_invalid")?;
        let value = value.trim();
        if name.eq_ignore_ascii_case("transfer-encoding") {
            return Err("candidate_http_invalid");
        }
        if name.eq_ignore_ascii_case("content-length") {
            if length.is_some() || !value.bytes().all(|b| b.is_ascii_digit()) {
                return Err("candidate_http_invalid");
            }
            length = Some(
                value
                    .parse::<usize>()
                    .map_err(|_| "candidate_http_invalid")?,
            );
        }
        if name.eq_ignore_ascii_case("content-type") {
            if json || value != "application/json" {
                return Err("candidate_http_invalid");
            }
            json = true;
        }
    }
    let length = length
        .filter(|n| *n <= MAX_BODY)
        .ok_or("candidate_http_invalid")?;
    if !json {
        return Err("candidate_http_invalid");
    }
    let mut body = vec![0; length];
    stream
        .read_exact(&mut body)
        .map_err(|_| "candidate_http_invalid")?;
    let mut extra = [0];
    if stream
        .read(&mut extra)
        .map_err(|_| "candidate_http_invalid")?
        != 0
    {
        return Err("candidate_http_invalid");
    }
    let inventory: ReviewInventory =
        serde_json::from_slice(&body).map_err(|_| "candidate_inventory_invalid")?;
    if inventory.activation_allowed
        || inventory.schema != "supported_exact_schema"
        || !inventory.tables.is_object()
    {
        return Err("candidate_inventory_invalid");
    }
    Ok(inventory)
}
#[cfg(test)]
mod tests {
    use super::*;
    fn wire(body: &str) -> Vec<u8> {
        format!("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nX-Secret: capability\r\n\r\n{}", body.len(), body).into_bytes()
    }
    #[test]
    fn bounded_typed_body_only() {
        let body = r#"{"health":{},"schema":"supported_exact_schema","tables":{},"projects":[],"context":[],"activation_allowed":false}"#;
        let raw = wire(body);
        assert!(serde_json::from_slice::<serde_json::Value>(&raw).is_err());
        let result = parse(&mut raw.as_slice()).unwrap();
        let decoded = serde_json::to_value(result).unwrap();
        assert_eq!(decoded["activation_allowed"], false);
        assert!(!decoded.to_string().contains("capability"));
        for bad in [
            raw[..raw.len() - 1].to_vec(),
            [raw.clone(), b"extra".to_vec()].concat(),
            wire("{}"),
            wire(body)
                .into_iter()
                .take(MAX_HEADER + 1)
                .collect::<Vec<_>>()
                .into_iter()
                .take(10)
                .collect(),
        ] {
            assert!(parse(&mut bad.as_slice()).is_err());
        }
        for header in [
            "HTTP/1.1 403 Forbidden\r\n\r\n",
            "HTTP/1.1 200 OK\r\nContent-Length: 4194305\r\n\r\n",
            "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n",
            "HTTP/1.1 200 OK\r\nContent-Length: 0\r\nContent-Length: 0\r\n\r\n",
        ] {
            assert!(parse(&mut header.as_bytes()).is_err());
        }
        assert!(parse(&mut vec![b'x'; MAX_HEADER + 1].as_slice()).is_err());
    }
}
