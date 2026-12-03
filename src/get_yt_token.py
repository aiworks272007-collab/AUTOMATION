"""One-time local helper to generate your YouTube OAuth Refresh Token safely."""

from __future__ import annotations

import json
import sys
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python -m src.get_yt_token path/to/client_secret.json")
        sys.exit(1)

    flow = InstalledAppFlow.from_client_secrets_file(sys.argv[1], SCOPES)
    creds = flow.run_local_server(port=0)
    data = json.loads(creds.to_json())
    print("\nCopy these 3 values into GitHub Secrets (NEVER paste them in code files):")
    print("YT_CLIENT_ID     =", data.get("client_id"))
    print("YT_CLIENT_SECRET =", data.get("client_secret"))
    print("YT_REFRESH_TOKEN =", data.get("refresh_token"))


if __name__ == "__main__":
    main()
