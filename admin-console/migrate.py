"""Run from any directory: python admin-console/migrate.py upgrade|status|check|history."""
import argparse
import json
import sys

from alembic import command
import db_migrations as migrations

def main():
    parser = argparse.ArgumentParser(description='OPENVOCS administration schema migrations')
    commands = parser.add_subparsers(dest='action', required=True)
    upgrade = commands.add_parser('upgrade', help='Back up and upgrade; stop the application first')
    upgrade.add_argument('--backup-dir', help='Private destination for pre-upgrade .sql.gz backups')
    commands.add_parser('status', help='Show database revision and applied migration checksums')
    commands.add_parser('check', help='Verify revision, released checksums and application schema')
    commands.add_parser('history', help='List available migration revisions without connecting to the database')
    revision = commands.add_parser('revision', help='Create a new empty revision for a reviewed future update')
    revision.add_argument('--message', '-m', required=True)
    args = parser.parse_args()
    try:
        if args.action == 'history':
            command.history(migrations.config(), verbose=True)
            return 0
        if args.action == 'revision':
            command.revision(migrations.config(), message=args.message)
            return 0
        from app import engine, metadata
        if args.action == 'upgrade':
            print(json.dumps(migrations.upgrade(engine, metadata, backup_dir=args.backup_dir), indent=2))
        elif args.action == 'status':
            print(json.dumps(migrations.status(engine), indent=2))
        else:
            migrations.require_current(engine, metadata)
            print('Database schema, revision and migration checksums verified.')
        return 0
    except Exception as error:
        print('Migration stopped: ' + str(error), file=sys.stderr)
        return 1

if __name__ == '__main__':
    raise SystemExit(main())
