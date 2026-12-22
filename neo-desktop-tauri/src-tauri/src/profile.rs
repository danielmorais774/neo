pub(crate) const DEV: bool = option_env!("NEO_DESKTOP_DEV").is_some();

pub(crate) const NAME: &str = if DEV {
    "Neo Desktop Dev"
} else {
    "Neo Desktop"
};

pub(crate) const STORAGE_DIR: &str = if DEV {
    "neo-desktop-dev"
} else {
    "neo-desktop"
};
