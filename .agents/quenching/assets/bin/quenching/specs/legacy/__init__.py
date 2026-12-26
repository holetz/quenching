"""The two old spec stores (GitHub Issues, Azure Boards), read only.

`cq specs migrate --to git` and `cq specs tracker-store` are what reads them. The package loads
`quenching.specs.backends` first because its write classes inherit the readers: without this line,
importing a reader before the backends would find that inheritance half done."""
import quenching.specs.backends  # noqa: F401
