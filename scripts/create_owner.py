"""Interactively create the first ELIO Owner account."""

from __future__ import annotations

import sys
from getpass import getpass

from services.owner_bootstrap import (
    OwnerAlreadyExistsError,
    OwnerBootstrapDatabaseError,
    OwnerBootstrapValidationError,
    bootstrap_owner,
)


def main() -> int:
    try:
        username = input("Owner username: ")
        password = getpass("Owner password: ")
        password_confirmation = getpass("Confirm password: ")
        bootstrap_owner(
            username=username,
            password=password,
            password_confirmation=password_confirmation,
        )
    except EOFError:
        print("Input canceled.", file=sys.stderr)
        return 1
    except OwnerAlreadyExistsError:
        print("An Owner account already exists. No account was created.", file=sys.stderr)
        return 1
    except OwnerBootstrapValidationError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except OwnerBootstrapDatabaseError:
        print("Could not create the Owner account. Check the database connection and try again.", file=sys.stderr)
        return 1

    print("Owner account created successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
