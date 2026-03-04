# bw - Bookworme CLI

The official command-line tool for Bookworme, the Sovereign Knowledge Infrastructure.

## Installation

```bash
pip install bookworme
```

Or from source:
```bash
git clone https://github.com/bookwormecom/bw
cd bw
pip install -e .
```

## Usage

### Authentication
```bash
bw auth login
```

### Upload Knowledge
```bash
bw vault push your-book.pdf
```

### Manage Vaults
```bash
bw vault list
bw vault toggle-public vault-id
```

## Security

The `bw` CLI uses OS-level secure credential storage and implements zero-text encryption to protect your knowledge before transmission.

## License

MIT