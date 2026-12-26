"""AnonWallet for Linux.

A native GTK wallet that drives the official ``monero-wallet-rpc`` process.
No cryptographic primitives are implemented here: keys, signing and address
derivation all happen inside Monero's audited code.
"""

__version__ = "0.2.0"
APP_ID = "anonwallet"
APP_NAME = "AnonWallet"
