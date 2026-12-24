"""What a database role can do beyond reading (ANT-125).

The least-privilege user that runs answers may hold exactly what the setup
in read_only_user.py grants: CONNECT on a database, USAGE on schemas and
SELECT on tables (without grant option). It is refused for anything else:

- any of SUPERUSER, CREATEROLE, CREATEDB, REPLICATION or BYPASSRLS;
- owning a table, type, schema, function, database or large object (an
  owner may change what it owns, whatever is granted);
- being a member of any role, whatever the role and whether or not it
  inherits it (a member can SET ROLE to it);
- any other ACL entry naming it: on databases, schemas, tables and their
  columns, functions (e.g. EXECUTE on pg_read_file), large objects, types,
  languages, foreign data wrappers and servers, parameters, and any
  default-privilege entry;
- being able to execute, through any grant including one to PUBLIC, a
  built-in function that initdb keeps from PUBLIC (pg_init_privs): e.g.
  pg_read_file, pg_ls_dir, pg_reload_conf, lo_import and lo_export (so
  lo_export with a readable large object is refused too);
- being able to execute any SECURITY DEFINER function outside pg_catalog
  and information_schema, whoever owns it: such a function runs with
  rights the reader does not have.

Requires Postgres 15 or later (pg_parameter_acl); on an older server the
check fails, so the setup and every answer are refused.

Only built-in roles (pg_*) are named in a message; any other role is only
counted, because its name may be a database username.
"""

from collections.abc import Sequence

import psycopg

from brutal_sql.db.read_only_errors import ReadOnlyUserError

ROLE_ATTRIBUTE_NAMES = (
    "SUPERUSER",
    "CREATEROLE",
    "CREATEDB",
    "REPLICATION",
    "BYPASSRLS",
    "OWNS OBJECTS",
    "CAN RUN A SECURITY DEFINER FUNCTION",
    "CAN RUN A RESTRICTED BUILT-IN FUNCTION",
)
BUILT_IN_ROLE_PREFIX = "pg_"
OWNS_OBJECTS = """EXISTS (SELECT 1 FROM pg_class WHERE relowner = role.oid)
        OR EXISTS (SELECT 1 FROM pg_type WHERE typowner = role.oid)
        OR EXISTS (SELECT 1 FROM pg_namespace WHERE nspowner = role.oid)
        OR EXISTS (SELECT 1 FROM pg_proc WHERE proowner = role.oid)
        OR EXISTS (SELECT 1 FROM pg_database WHERE datdba = role.oid)
        OR EXISTS (SELECT 1 FROM pg_largeobject_metadata WHERE lomowner = role.oid)"""
RUNS_DEFINER = """EXISTS (SELECT 1 FROM pg_proc AS function
        JOIN pg_namespace AS space ON space.oid = function.pronamespace
        WHERE function.prosecdef
        AND space.nspname NOT IN ('pg_catalog', 'information_schema')
        AND has_function_privilege(role.oid, function.oid, 'EXECUTE'))"""
RUNS_RESTRICTED_BUILT_IN = """EXISTS (SELECT 1 FROM pg_init_privs AS initial
        WHERE initial.classoid = 'pg_proc'::regclass AND initial.privtype = 'i'
        AND NOT EXISTS (SELECT 1 FROM aclexplode(initial.initprivs) AS entry
                        WHERE entry.grantee = 0
                        AND entry.privilege_type = 'EXECUTE')
        AND has_function_privilege(role.oid, initial.objoid, 'EXECUTE'))"""
ACL_ENTRIES = """
    SELECT 'database' AS kind, (aclexplode(datacl)).* FROM pg_database
    UNION ALL SELECT 'schema', (aclexplode(nspacl)).* FROM pg_namespace
    UNION ALL SELECT 'table', (aclexplode(relacl)).* FROM pg_class
    UNION ALL SELECT 'column', (aclexplode(attacl)).* FROM pg_attribute
    UNION ALL SELECT 'function', (aclexplode(proacl)).* FROM pg_proc
    UNION ALL SELECT 'large object', (aclexplode(lomacl)).*
        FROM pg_largeobject_metadata
    UNION ALL SELECT 'default privilege', (aclexplode(defaclacl)).*
        FROM pg_default_acl
    UNION ALL SELECT 'type', (aclexplode(typacl)).* FROM pg_type
    UNION ALL SELECT 'language', (aclexplode(lanacl)).* FROM pg_language
    UNION ALL SELECT 'foreign data wrapper', (aclexplode(fdwacl)).*
        FROM pg_foreign_data_wrapper
    UNION ALL SELECT 'foreign server', (aclexplode(srvacl)).* FROM pg_foreign_server
    UNION ALL SELECT 'parameter', (aclexplode(paracl)).* FROM pg_parameter_acl"""
EXTRA_GRANTS = f"""ARRAY(SELECT DISTINCT entry.privilege_type || ' on ' || entry.kind
        || CASE WHEN entry.is_grantable THEN ' with grant option' ELSE '' END
        FROM ({ACL_ENTRIES}) AS entry
        WHERE entry.grantee = role.oid
        AND (entry.is_grantable OR (entry.kind, entry.privilege_type) NOT IN (
            ('database', 'CONNECT'), ('schema', 'USAGE'), ('table', 'SELECT')))
        ORDER BY 1)"""
ROLE_PRIVILEGES = f"""SELECT role.rolsuper, role.rolcreaterole, role.rolcreatedb,
    role.rolreplication, role.rolbypassrls,
    {OWNS_OBJECTS},
    {RUNS_DEFINER},
    {RUNS_RESTRICTED_BUILT_IN},
    ARRAY(SELECT granted.rolname FROM pg_auth_members AS membership
          JOIN pg_roles AS granted ON granted.oid = membership.roleid
          WHERE membership.member = role.oid ORDER BY 1),
    {EXTRA_GRANTS}
FROM pg_roles AS role WHERE role.rolname = %(name)s"""


def find_extra_privileges(connection: psycopg.Connection, role_name: str) -> list[str]:
    """Return what role_name can do beyond reading (see extra_privileges).

    An empty list means it can only read; ["UNKNOWN ROLE"] means it does
    not exist.
    """
    row = connection.execute(ROLE_PRIVILEGES, {"name": role_name}).fetchone()
    return extra_privileges(row)


def extra_privileges(row: Sequence[object] | None) -> list[str]:
    """Return the flags set in row, its role memberships, then its grants.

    row is a ROLE_PRIVILEGES row: the eight flags of ROLE_ATTRIBUTE_NAMES,
    the names of the roles it is a member of, then its grants beyond
    reading (e.g. "EXECUTE on function"). Built-in roles are named
    ("member of pg_signal_backend"), other roles counted ("member of 1
    other role"). None (no such role) gives ["UNKNOWN ROLE"]. Raises
    ReadOnlyUserError for a row of another shape.
    """
    if row is None:
        return ["UNKNOWN ROLE"]
    flag_count = len(ROLE_ATTRIBUTE_NAMES)
    lists = row[flag_count:]
    if len(lists) != 2 or not all(isinstance(each, list) for each in lists):
        raise ReadOnlyUserError("expected eight flags, a role list and a grant list")
    extra = [name for name, flag in zip(ROLE_ATTRIBUTE_NAMES, row) if flag]
    return extra + _memberships(lists[0]) + [str(grant) for grant in lists[1]]


def _memberships(roles: list[str]) -> list[str]:
    """Name each built-in role; count the others, whose names may be users."""
    named = [
        f"member of {role}" for role in roles if role.startswith(BUILT_IN_ROLE_PREFIX)
    ]
    others = len(roles) - len(named)
    if others:
        named.append(f"member of {others} other role{'s' if others > 1 else ''}")
    return named
