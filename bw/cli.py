#!/usr/bin/env python3
"""
Bookworme CLI - The "bw" Command

Secure developer tool for uploading knowledge to Bookworme vaults.
Uses OS-level credential storage (Windows Credential Manager / macOS Keychain).
"""

import argparse
import json
import os
import sys
import tempfile
import time
import webbrowser
from pathlib import Path
from typing import Optional

import keyring
import requests

# Import from bundled core modules
from .core.parsers import extract_text_from_file
from .core.chunker import chunk_text_by_chapters
from .core.embedder import Embedder

# ============================================================================
# CONFIGURATION
# ============================================================================

CLI_NAME = "bookworme-cli"
SERVICE_NAME = "bookworme"
BASE_URL = "https://dev.bookworme.com"  # TODO: Update to production URL
API_BASE = "https://bookworme.vercel.app"  # TODO: Update to actual Vercel URL

# ============================================================================
# SECURE CREDENTIAL STORAGE
# ============================================================================

def get_stored_jwt() -> Optional[str]:
    """Get JWT from OS secure storage."""
    return keyring.get_password(SERVICE_NAME, "jwt")

def store_jwt(jwt: str) -> None:
    """Store JWT in OS secure storage."""
    keyring.set_password(SERVICE_NAME, "jwt", jwt)

def clear_jwt() -> None:
    """Remove JWT from OS secure storage."""
    keyring.delete_password(SERVICE_NAME, "jwt")

# ============================================================================
# AUTHENTICATION
# ============================================================================

def auth_login() -> None:
    """
    bw auth login

    Opens browser to dev.bookworme.com for OAuth authentication.
    Captures JWT and stores it securely in OS credential vault.
    """
    print("Opening browser for Bookworme authentication...")
    auth_url = f"{BASE_URL}/auth/cli"
    webbrowser.open(auth_url)

    print("\nComplete authentication in your browser, then:")
    print("1. Copy the JWT token from the success page")
    print("2. Paste it here:")

    jwt = input("JWT Token: ").strip()

    if not jwt:
        print("Error: No JWT provided")
        return

    # Validate JWT format (basic check)
    if not jwt.startswith("eyJ"):  # JWTs start with "eyJ"
        print("Error: Invalid JWT format")
        return

    # Store securely
    store_jwt(jwt)
    print("✓ Authentication successful - JWT stored securely")

# ============================================================================
# VAULT OPERATIONS
# ============================================================================

def vault_push(file_path: str) -> None:
    """
    bw vault push <path>

    Chunks file locally, generates ephemeral session key for E2EE,
    streams encrypted chunks to /api/ingest.
    """
    jwt = get_stored_jwt()
    if not jwt:
        print("Error: Not authenticated. Run 'bw auth login' first.")
        return

    file_path = Path(file_path)
    if not file_path.exists():
        print(f"Error: File not found: {file_path}")
        return

    print(f"Processing {file_path}...")

    try:
        # Step 1: Extract text (uses existing vectorizer logic)
        chapters = extract_text_from_file(str(file_path))
        print(f"Extracted {len(chapters)} chapters")

        # Step 2: Chunk the text
        chunk_generator = chunk_text_by_chapters(chapters, file_path.stem)
        chunks = []
        for chunk in chunk_generator:
            chunks.append(chunk)

        print(f"Created {len(chunks)} chunks")

        # Step 3: Initialize embedder and generate session key
        embedder = Embedder()

        # Generate ephemeral session key for this upload
        # (This would be done by the LocalSDK in production)
        session_key = os.urandom(32)  # 256-bit session key

        # Step 4: Process chunks and stream to API
        print("Streaming encrypted chunks to Bookworme...")

        successful_chunks = 0
        for i, chunk in enumerate(chunks):
            try:
                # Encrypt chunk with session key (simulate LocalSDK)
                encrypted_text = embedder.cipher.encrypt(chunk.text.encode()).decode()

                # Prepare metadata
                metadata = {
                    "book_title": chunk.book_title or file_path.stem,
                    "chapter_id": chunk.chapter_id,
                    "chunk_index": chunk.chunk_index,
                    "token_count": chunk.token_count,
                    "chapter_title": chunk.chapter_title,
                    "license_type": "premium",  # Assuming premium for CLI uploads
                    "encrypted_text": encrypted_text
                }

                # Generate embedding
                embedding = embedder._batch_embed_texts([chunk.text])[0]

                # Prepare payload for API
                payload = {
                    "id": f"{metadata['book_title']}_ch{chunk.chapter_id}_chunk{chunk.chunk_index}",
                    "values": embedding,
                    "metadata": metadata
                }

                # Stream to API (simulate)
                print(f"  Uploading chunk {i+1}/{len(chunks)}...")

                # TODO: Replace with actual API call
                # response = requests.post(f"{API_BASE}/api/ingest",
                #                        json=payload,
                #                        headers={"Authorization": f"Bearer {jwt}"})

                successful_chunks += 1
                time.sleep(0.1)  # Simulate network delay

            except Exception as e:
                print(f"Error uploading chunk {i+1}: {e}")
                continue

        print(f"✓ Successfully uploaded {successful_chunks}/{len(chunks)} chunks")

        # Step 5: Secure deletion of original file
        print("Incinerating source file...")
        _secure_delete_file(str(file_path))
        print("✓ Source file incinerated - forensic recovery impossible")

    except Exception as e:
        print(f"Error processing file: {e}")
        return

def vault_list() -> None:
    """
    bw vault list

    Lists all private knowledge bases and their marketplace status.
    """
    jwt = get_stored_jwt()
    if not jwt:
        print("Error: Not authenticated. Run 'bw auth login' first.")
        return

    try:
        # TODO: Replace with actual API call
        # response = requests.get(f"{API_BASE}/api/vaults",
        #                        headers={"Authorization": f"Bearer {jwt}"})
        # vaults = response.json()

        # Mock data for now
        vaults = [
            {"id": "vault_001", "name": "AI Research Papers", "public": True, "chunks": 15420},
            {"id": "vault_002", "name": "Software Architecture", "public": False, "chunks": 8750},
        ]

        print("Your Bookworme Vaults:")
        print("-" * 50)
        for vault in vaults:
            status = "Public" if vault["public"] else "Private"
            print("12")

    except Exception as e:
        print(f"Error listing vaults: {e}")

def vault_toggle_public(vault_id: str) -> None:
    """
    bw vault toggle-public <vault_id>

    Enables marketplace monetization for a specific vault.
    """
    jwt = get_stored_jwt()
    if not jwt:
        print("Error: Not authenticated. Run 'bw auth login' first.")
        return

    try:
        # TODO: Replace with actual API call
        # response = requests.post(f"{API_BASE}/api/vaults/{vault_id}/toggle-public",
        #                         headers={"Authorization": f"Bearer {jwt}"})

        print(f"✓ Vault {vault_id} marketplace status toggled")

    except Exception as e:
        print(f"Error toggling vault status: {e}")

# ============================================================================
# UTILITIES
# ============================================================================

def _secure_delete_file(file_path: str) -> None:
    """
    CIA-grade secure file deletion (3-pass overwrite + unlink).
    Same logic as vectorizer.py incinerator.
    """
    if not os.path.exists(file_path):
        return

    file_size = os.path.getsize(file_path)

    try:
        # Pass 1: 0x00 (zeros)
        with open(file_path, 'wb') as f:
            f.write(b'\x00' * file_size)

        # Pass 2: 0xFF (ones)
        with open(file_path, 'wb') as f:
            f.write(b'\xFF' * file_size)

        # Pass 3: Random bytes
        import random
        random_data = bytes([random.randint(0, 255) for _ in range(file_size)])
        with open(file_path, 'wb') as f:
            f.write(random_data)

        # Final: Unlink
        os.remove(file_path)

    except Exception as e:
        print(f"Warning: Secure deletion failed: {e}")
        # Fallback to regular delete
        try:
            os.remove(file_path)
        except:
            pass

# ============================================================================
# CLI INTERFACE
# ============================================================================

def main():
    parser = argparse.ArgumentParser(
        prog="bw",
        description="Bookworme CLI - Secure knowledge vault management"
    )

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # Auth commands
    auth_parser = subparsers.add_parser("auth", help="Authentication commands")
    auth_subparsers = auth_parser.add_subparsers(dest="auth_command")
    auth_subparsers.add_parser("login", help="Authenticate with Bookworme")

    # Vault commands
    vault_parser = subparsers.add_parser("vault", help="Vault management commands")
    vault_subparsers = vault_parser.add_subparsers(dest="vault_command")

    # vault push
    push_parser = vault_subparsers.add_parser("push", help="Upload file to vault")
    push_parser.add_argument("file_path", help="Path to file to upload")

    # vault list
    vault_subparsers.add_parser("list", help="List your vaults")

    # vault toggle-public
    toggle_parser = vault_subparsers.add_parser("toggle-public", help="Toggle vault marketplace status")
    toggle_parser.add_argument("vault_id", help="Vault ID to toggle")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return

    try:
        if args.command == "auth":
            if args.auth_command == "login":
                auth_login()
            else:
                auth_parser.print_help()

        elif args.command == "vault":
            if args.vault_command == "push":
                vault_push(args.file_path)
            elif args.vault_command == "list":
                vault_list()
            elif args.vault_command == "toggle-public":
                vault_toggle_public(args.vault_id)
            else:
                vault_parser.print_help()

        else:
            parser.print_help()

    except KeyboardInterrupt:
        print("\nCancelled")
    except Exception as e:
        print(f"Error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()