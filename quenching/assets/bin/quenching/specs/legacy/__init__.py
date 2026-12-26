"""The two old spec stores (GitHub Issues, Azure Boards), read only.

`cq specs migrate --to git` and `cq specs tracker-store` are what reads them. The package loads
both adapters first because their write classes inherit the readers: without these lines, importing
a reader before its adapter would find that inheritance half done."""
import quenching.specs.backends.azure
import quenching.specs.backends.github  # noqa: F401
