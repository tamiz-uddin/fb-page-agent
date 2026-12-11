"""Print the model IDs the configured provider offers (the Settings page shows the same list).

Usage: python list_models.py   (prints model IDs only, never the key)
"""
import ai_provider
import db


def main() -> None:
    db.init()
    for model in ai_provider.list_models(ai_provider.current()):
        print(model)


if __name__ == "__main__":
    main()
