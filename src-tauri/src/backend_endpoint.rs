//! Public loopback routing only. Never conveys private owner-channel authority.
pub struct Selection(pub Result<u16, &'static str>);
impl Default for Selection {
    fn default() -> Self {
        Self(from_env())
    }
}
pub fn parse(value: Option<&str>) -> Result<u16, &'static str> {
    let Some(value) = value else { return Ok(8420) };
    if value.is_empty() || !value.bytes().all(|b| b.is_ascii_digit()) {
        return Err("invalid_ATC_SERVER_PORT");
    }
    value
        .parse::<u16>()
        .ok()
        .filter(|p| *p != 0)
        .ok_or("invalid_ATC_SERVER_PORT")
}

pub fn from_env() -> Result<u16, &'static str> {
    match std::env::var("ATC_SERVER_PORT") {
        Ok(value) => parse(Some(&value)),
        Err(std::env::VarError::NotPresent) => parse(None),
        Err(_) => Err("invalid_ATC_SERVER_PORT"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn selection_is_loopback_port_not_url() {
        assert_eq!(parse(None), Ok(8420));
        assert_eq!(parse(Some("18427")), Ok(18427));
        assert_eq!(parse(Some("65535")), Ok(65535));
        for invalid in [
            "",
            "0",
            "65536",
            "-1",
            "+8420",
            " 8420",
            "8420\n",
            "https://example.com",
            "127.0.0.1:8420",
        ] {
            assert!(parse(Some(invalid)).is_err(), "{invalid:?}");
        }
    }
}
