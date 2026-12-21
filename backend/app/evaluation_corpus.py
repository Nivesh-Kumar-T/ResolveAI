"""Frozen, explicitly reviewed source bytes for evaluation retrieval."""
from sqlalchemy import and_, or_

# The committed bytes and their platform line-ending forms are accepted.
CANONICAL_CHECKSUMS = {
    "resolveai:runbook:checkout": (
        "0081250062760049044f16ba9c1f6df9df0c30d86dd0f7cd34fbd7268a358f1b",
        "91eff364636823c9695e09ebcd1067268ef15e35e4c57d258d54d321cc05ca99",
        "b5e58dc7fe6b9d514a3fc9c7800849f37720a177379a13d91312c2c3bf39f007"),
    "resolveai:runbook:telemetry": (
        "f493592f2860bd036a88094bf96e7ea63d4523dbd7317989103ccb03629589f2",
        "bc9dc33ce14c309e4da186db725cd188f665a696d355a644d6bab59081bbc398",
        "7c5fc949b4daa9fd1a09da359f6e00b1d66702fd12dc2496c08b2c2ae404f2eb"),
    "postgresql:16:text-search": (
        "954c18ee4e5973d535e1e91f81bc11066e6e5ac4f1069f45fad503b2e017d9f1",
        "c55462b334f1068c55ded21eb032e8b43ff60c8f61a13d4c84762887f04738a6",
        "376f27d8f4f9656b5fd8f262610a4c5aa4902260babb8dde12d8ff5c509a78eb"),
    "resolveai:runbook:retrieval": (
        "f4ee776e9b0acd43d472b4fb1108ad1f5bf23d142adf0a5f5a8b23ff4325af2a",
        "7ba694666573ceaa9e214d77909139e274a7e8549fcec5de45db29aa951c3928"),
}
REVIEWED_PREFIX = "resolveai:reviewed-incident:"


def canonical(source_key, checksum):
    return checksum in CANONICAL_CHECKSUMS.get(source_key, ())


def evaluation_condition(documents, versions):
    return and_(versions.c.document_type.in_(["runbook", "documentation"]),
                or_(*(and_(documents.c.source_key == key, versions.c.checksum.in_(hashes))
                      for key, hashes in CANONICAL_CHECKSUMS.items())))
