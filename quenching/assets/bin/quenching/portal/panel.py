"""The panel contract of the portal: what a screen declares, how it summarizes its front and what waits for a person.

Ported from bricksmith (`src/bricksmith/portal/panel.py`). A panel is a plain Python object, testable without a
server. It declares its identity (`id`, `title`, `section`, `order`), its screen module, its data source and the CLI
command equivalent to its screen; it answers `Panel.summary` (one `Summary`), `Panel.inbox` (the `InboxItem` waiting
for someone) and the named reads of `Panel.reads`, which the server mounts under `GET /api/panels/<id>/<read>`, and
the named `Action` of `Panel.writes`, mounted under `POST /api/panels/<id>/<write>`. An action names the role-policy
action it is (`specs/roles.py`), which the server checks before running it. A write or a read refuses by raising
`Refused` with its status and code. A panel that cannot work in this project says why through `Panel.available`; the
shell then shows it `unknown` with that reason instead of calling it.

A project extends the portal with panels of its own (`extension.py`), under the contract version declared there. What
an extension may rest on: the exports of `host.py` and the kit, and `Panel`'s attributes.
"""
from __future__ import annotations

import contextlib
import re
import sys
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from quenching.common.leak import shown_error
from quenching.common.config import config_name, posix_path
from quenching.common.language import DEFAULT
from quenching.common.refusal import refusal_kind
from quenching.portal.words import Written, noted, tr

#: The states of a summary, lightest first: the aggregate of many panels is the heaviest of them.
STATES = ("ok", "unknown", "running", "attention", "critical")
#: The sections of the navigation, in the order the shell shows them (Início, Trabalho, Configuração).
SECTIONS = ("overview", "work", "settings")
#: The role-policy actions a write may name (`quenching.specs.roles.ACTIONS`, repeated: this pillar
#: never imports `specs`).
ACTIONS = ("capture", "prioritize", "approve", "plan", "scope", "assign", "triage")
#: Asking for work: no action of the role policy covers it, so a host opens it by a name of its own
#: (the role module of the specs pillar repeats it).
REQUEST = "request"
#: The names that open a write of the core to a host.
OPENABLE = (*ACTIONS, REQUEST)
#: What a host may name in `embed(writes=…)` and `Caller.writes`: the actions of the role policy and `request`, each one
#: opening the writes of the core it names, and `rank`, accepted with no effect. None of them stands for all.
HOST_WRITES = (*OPENABLE, "rank")
#: An extension's own action, `<extension>:<name>`: outside the role policy, granted by the host (`Caller.actions`).
_OWN_ACTION = re.compile(r"[a-z0-9-]+:[a-z0-9-]+")
_WEIGHT = {state: weight for weight, state in enumerate(STATES)}

Read = Callable[["PortalContext", Mapping[str, str]], Any]
Run = Callable[["PortalContext", Mapping[str, Any]], Any]


#: The one sentence a screen shows for each code of a refusal, saying what to correct. A code that is not here gets
#: `_UNKNOWN`. None of them holds a word of what git, the remote, a tracker or an exception said.
_SAID = {code: said for codes, said in {
    ("sp-portal-auth",):
        noted("o remoto recusou o acesso: confira a credencial e a permissão no repositório; o detalhe "
              "está no terminal do portal"),
    ("sp-git-fetch-failed", "sp-git-failed"):
        noted("o git ou o remoto do store não respondeu e nada foi gravado: confira a rede, o endereço "
              "e o acesso ao remoto; o detalhe está no terminal do portal"),
    ("sp-git-push-failed", "sp-git-push-unanswered", "sp-git-deadline", "sp-portal-send", "sp-portal-refused"):
        noted("o envio ao remoto não se completou: confira a rede e o acesso ao remoto e envie de novo; "
              "o detalhe está no terminal do portal"),
    ("sp-git-no-remote",):
        noted("este repositório não tem o remoto do store: adicione o remoto; o detalhe está no "
              "terminal do portal"),
    ("sp-git-read-only", "sp-read-only"):
        noted("o store não aceita escrita aqui: confira a permissão e o modo do portal; o detalhe está "
              "no terminal do portal"),
    ("sp-git-stale-write", "sp-git-cas-exhausted", "sp-section-changed", "sp-append-conflict", "sp-milestone-changed", "sp-okr-changed", "cq-config-changed"):
        noted("o store mudou depois da leitura: recarregue e tente de novo; o detalhe está no terminal "
              "do portal"),
    ("sp-git-id-taken",):
        noted("outro clone já criou uma spec com o mesmo número: atualize o store e tente de novo; o "
              "detalhe está no terminal do portal"),
    ("sp-role-forbidden",):
        noted("o seu papel não permite esta ação: peça a quem tem o papel; o detalhe está no terminal "
              "do portal"),
    ("sp-role-no-person",):
        noted("você não tem um papel no diretório de pessoas deste projeto, e nada foi gravado: peça a quem cuida do "
              "diretório; o detalhe está no terminal do portal"),
    ("sp-role-policy-unread", "sp-role-policy-malformed"):
        noted("a política de papéis não pôde ser lida e nada foi gravado: confira "
              "{file} e o acesso ao remoto; o detalhe está no terminal do "
              "portal"),
    ("sp-leak",):
        noted("o texto tem um conteúdo que o store não grava: remova e envie de novo; o detalhe está no "
              "terminal do portal"),
    ("sp-bad-title",):
        noted("o título precisa ser uma linha só, sem caracteres de controle: corrija o título; o "
              "detalhe está no terminal do portal"),
    ("sp-subject-unknown", "sp-no-subject"):
        noted("escolha um assunto declarado no store; o detalhe está no terminal do portal"),
    ("sp-type-unknown", "sp-type-reserved"):
        noted("escolha um tipo declarado no store; o detalhe está no terminal do portal"),
    ("sp-write-nested-heading", "sp-write-unclosed-fence", "sp-write-omitted-notice", "sp-write-empty-body", "sp-write-mojibake", "sp-note-invalid"):
        noted("o texto não pode ser gravado assim: corrija o texto e envie de novo; o detalhe está no "
              "terminal do portal"),
    ("sp-unknown-id", "sp-not-found", "sp-find-no-match"):
        noted("a spec não foi encontrada no store: recarregue e escolha de novo; o detalhe está no "
              "terminal do portal"),
    ("sp-unknown-milestone", "sp-milestone-gone", "sp-unknown-project", "sp-unknown-team", "sp-unknown-area", "sp-unknown-okr", "sp-unknown-kr", "sp-unknown-step", "sp-note-unknown", "sp-note-bad-target"):
        noted("o item escolhido não existe no store: recarregue e escolha de novo; o detalhe está no "
              "terminal do portal"),
    ("sp-approve-not-ready",):
        noted("a spec não está pronta: preencha as seções que faltam; o detalhe está no terminal do "
              "portal"),
    ("sp-approved-agent-human", "sp-epic-level-no-approval"):
        noted("esta spec não pode ser aprovada por aqui: confira quem aprova e o que é aprovado; o "
              "detalhe está no terminal do portal"),
    ("sp-record-write-once",):
        noted("este registro já foi gravado: recarregue e confira; o detalhe está no terminal do portal"),
    ("sp-note-no-reader",):
        noted("nenhuma pessoa do diretório corresponde a esta identidade: cadastre a pessoa; o detalhe "
              "está no terminal do portal"),
    ("sp-link-cycle", "sp-link-member-cycle", "sp-dep-cycle", "sp-link-self"):
        noted("a ligação criaria um ciclo: escolha outra spec; o detalhe está no terminal do portal"),
    ("sp-link-duplicate-member", "sp-feature-shared"):
        noted("a spec já está ligada: recarregue e confira a lista; o detalhe está no terminal do "
              "portal"),
    ("sp-milestone-unsupported", "sp-place-unsupported", "sp-element-unsupported"):
        noted("este store não grava isso: declare na configuração do projeto; o detalhe está no "
              "terminal do portal"),
    ("sp-place-invalid",):
        noted("a seleção não pode ser ligada assim: confira as specs e o destino; o detalhe está no "
              "terminal do portal"),
    ("sp-okr-invalid", "sp-okr-no-evidence", "sp-okr-unit", "sp-okr-too-many", "sp-okr-locked"):
        noted("o objetivo ou resultado não aceita este valor: confira os campos e a evidência; o "
              "detalhe está no terminal do portal"),
    ("sp-effort-bad-band", "sp-effort-bad-value", "sp-effort-bad-why", "sp-effort-incomplete", "sp-effort-no-why", "sp-effort-no-comparables", "sp-effort-conflict"):
        noted("o esforço não pode ser fixado assim: confira os valores e o motivo; o detalhe está no "
              "terminal do portal"),
    ("sp-identity-not-allowed", "sp-identity-allowlist-invalid"):
        noted("o e-mail do git não é aceito pelo projeto: ajuste a identidade do git; o detalhe está no "
              "terminal do portal"),
    ("cq-config-value-invalid", "cq-config-key-unknown", "cq-config-scope-project", "cq-config-scope-private", "sp-settings-bad-input", "sp-settings-bad-layer", "sp-settings-refused", "cq-config-unparseable", "cq-config-path-not-object", "cq-config-too-deep", "sp-settings-output", "cq-config-scope", "cq-config-duplicate-key", "cq-config-elements", "cq-config-role-agent", "cq-config-no-branch", "cq-config-branch-unread", "sp-settings-unwritable"):
        noted("a configuração não foi gravada: confira a chave, o valor, a camada e o arquivo; o "
              "detalhe está no terminal do portal"),
    ("sp-settings-version-missing", "sp-deploy-plan-changed", "sp-deploy-bad-plan"):
        noted("a prévia não vale mais: veja a prévia de novo e confirme; o detalhe está no terminal do "
              "portal"),
    ("sp-deploy-busy",):
        noted("há outro deploy em andamento: espere e tente de novo; o detalhe está no terminal do "
              "portal"),
    ("sp-deploy-refused", "sp-deploy-bad-modules", "sp-deploy-output", "sp-modules-source"):
        noted("o deploy foi recusado: confira os módulos escolhidos e os conflitos do plano; o detalhe "
              "está no terminal do portal"),
    ("sp-request-decided", "sp-request-not-requested"):
        noted("este pedido já foi decidido e nada foi gravado: recarregue; o detalhe está no terminal do portal"),
    ("sp-request-missing-field",):
        noted("falta um campo para decidir o pedido: preencha tipo, time, pergunta ou motivo e envie de novo; o "
              "detalhe está no terminal do portal"),
    ("sp-request-reason",):
        noted("abandonar pede um motivo curto, sem e-mail: escreva-o e envie de novo; o detalhe está no terminal "
              "do portal"),
    ("sp-request-email",):
        noted("um pedido não leva endereço de e-mail: remova e envie de novo; o detalhe está no terminal do portal"),
    ("sp-milestone-bad-date",):
        noted("um marco tem uma data que não é um dia: escreva-a como AAAA-MM-DD; o detalhe está no terminal do portal"),
    ("sp-milestone-bad-order",):
        noted("a ordem de um marco não é um número inteiro positivo: corrija a ordem do marco; o detalhe está no terminal do portal"),
    ("sp-link-missing-member",):
        noted("o épico lista uma spec que não existe: corrija o número ou tire o item; o detalhe está no terminal do portal"),
    ("sp-link-unknown-dependency",):
        noted("a ligação vem depois de um item que o épico não tem: escolha um item da própria lista; o detalhe está no terminal do portal"),
    ("sp-link-too-large",):
        noted("o épico tem itens demais para um card: divida a composição; o detalhe está no terminal do portal"),
    ("sp-link-member-unreadable",):
        noted("o store de uma spec do épico não pôde ser lido: confira o acesso a ele e tente de novo; o detalhe está no terminal do portal"),
    ("sp-dep-missing",):
        noted("uma dependência aponta para uma spec que não existe: corrija o número ou tire a dependência; o detalhe está no terminal do portal"),
    ("sp-dep-self",):
        noted("a spec depende dela mesma: tire o próprio número das dependências; o detalhe está no terminal do portal"),
    ("sp-dep-dropped",):
        noted("uma dependência foi abandonada: tire-a ou troque por outra spec; o detalhe está no terminal do portal"),
    ("sp-scope-conflict",):
        noted("o pedido juntou opções que não combinam: mude uma coisa de cada vez e envie de novo; o detalhe está no terminal do portal"),
    ("sp-unplaced-unread",):
        noted("um projeto do store não pôde ser lido, e não se sabe o que está sem lugar: rode `cq specs doctor` e corrija o que ele apontar; o detalhe está no terminal do portal"),
}.items() for code in codes}
_UNKNOWN = noted("o store recusou o pedido; o detalhe está no terminal do portal")
#: The sentences of `_SAID` that say nothing was written, without that: for a failure that came after a write was kept.
_UNCLAIMED = {code: said for codes, said in {
    ("sp-git-fetch-failed", "sp-git-failed"):
        noted("o git ou o remoto do store não respondeu: confira a rede, o endereço e o acesso ao remoto; o "
              "detalhe está no terminal do portal"),
    ("sp-role-policy-unread", "sp-role-policy-malformed"):
        noted("a política de papéis não pôde ser lida: confira {file} e o acesso ao remoto; o detalhe está no "
              "terminal do portal"),
}.items() for code in codes}
#: The code whose sentence says what happened to a call of each kind, for a code that has none of its own.
_TYPICAL = {"stale": "sp-git-stale-write", "unanswered": "sp-git-push-unanswered", "unreachable": "sp-git-fetch-failed"}
#: What of `extra` stays with a refusal whose words are hidden: what the page acts on.
_KEPT = ("created", "changed", "conflicts", "plan", "unknown", "action", "actor", "actorRoles", "allowed")
#: What a verb's refusal says in quenching's own words, kept for a code of the list: the roles that may act and what
#: to do about it.
_OURS = ("remedy", "allowed", "config")
#: How much of a refusal is printed, half from each end: git says the cause last.
_READ = 2000


@lru_cache(maxsize=64)          # a page that polls says each refusal once; a write says its own again
def _log(line: str) -> None:
    with contextlib.suppress(Exception):
        print(f"quenching portal: refused: {line}", file=sys.stderr)


def _sentence(code: str) -> str:
    """The code to look up: this one, or the typical one of its kind."""
    return code if code in _SAID else _TYPICAL.get(refusal_kind({"code": code}), code)


def said_by(payload: Mapping[str, Any]) -> dict[str, Any]:
    """What a verb's refusal carries into the `Refused` a panel raises for it."""
    return {k: payload[k] for k in _OURS if k in payload}


def shown_reason(message: object, code: str = "", config: str | None = None,
                 allowed: Iterable[str] | None = None) -> Written:
    """What a screen says of a refusal. A sentence the portal wrote (`tr`) stays; any other text is printed on the
    portal's terminal and the screen gets the sentence of its `code`: the words of git carry the address of a remote and
    paths of this machine in more shapes than a pattern can list."""
    if isinstance(message, Written):
        return message
    text = str(message)
    if len(text) > _READ:
        text = text[:_READ // 2] + " … " + text[-_READ // 2:]
    _log(f"{code}: {shown_error(' '.join(text.split()))}")
    if code == "sp-role-forbidden" and allowed:
        return tr("esta ação é de {roles}: peça a quem tem o papel; o detalhe está no terminal do portal",
                  roles=tr(" ou ").join(allowed))
    return tr(_SAID.get(_sentence(code), _UNKNOWN), file=posix_path(config_name(config)))      # a name, never a path


def kept_reason(message: object, code: str) -> Written:
    """`shown_reason` of a failure that came after a write was kept: it never says that nothing was written."""
    said = shown_reason(message, code)
    held = _UNCLAIMED.get(_sentence(code))
    return tr(held, file=posix_path(config_name(None))) if held else said


class Refused(Exception):
    """A read or write that refuses: the HTTP status, the refusal code and the message the page shows.

    `extra` is merged into the error body (a `remedy`, the `plan` that replaces a stale one). `message` is what
    `shown_reason` answers for what was given, which is in `given`: the words of a project's own panel, that the server
    sends as they are."""

    def __init__(self, status: int, code: str, message: str, extra: Mapping[str, Any] | None = None) -> None:
        self.status, self.code, self.given = status, code, message
        self.message = shown_reason(message, code, (extra or {}).get("config"), (extra or {}).get("allowed"))
        super().__init__(self.message)
        self.extra = dict(extra or {})
        self.given_extra = self.extra
        if not isinstance(message, Written):
            self.extra = {k: v for k, v in self.extra.items() if k in _KEPT or k == "remedy" and _sentence(code) in _SAID}
            if isinstance(self.extra.get("remedy"), str):
                self.extra["remedy"] = shown_error(self.extra["remedy"])       # no path of this machine


class NotSetUp(str):
    """The reason `Panel.available` gives when nobody set the panel up here: no fault, so the menu marks none."""

    __slots__ = ()


@dataclass(frozen=True)
class Request:
    """What an embedding host is asked about: the method, the target and the headers, their names in lower case."""

    method: str
    target: str
    headers: Mapping[str, str] = field(repr=False)


@dataclass(frozen=True)
class Caller:
    """The person of one request, as the host that embeds the portal vouches for them.

    `id` is what keeps one person's state apart from another's. `actions` is what they may do of the extensions' own
    (`<extension>:<name>`), nothing by default. An action of the core is refused here rather than ignored: a host that
    already sent one would gain writes on the day the core takes them.
    `person` is their id in `specs.people`, given only when the host knows it: a login that happens to equal somebody's
    handle is never taken for them. `credential` is for the host's own panels; the core neither reads nor shows it.
    `writes` is which of the actions the host opened (`embed(writes=…)`) this person has, none by default; one the host
    did not open stays closed. A write also needs `person`, and their role."""

    id: str
    actions: frozenset[str] = frozenset()
    person: str = ""
    credential: Any = field(default=None, repr=False, compare=False)
    writes: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("a caller needs an id")
        if not isinstance(self.person, str):
            raise ValueError("a caller's person must be text")
        if isinstance(self.actions, (str, bytes, Mapping)):
            raise ValueError("a caller's actions must be a set of names")
        actions = tuple(self.actions)       # read once: checking an iterator would use it up
        if not all(isinstance(a, str) for a in actions):
            raise ValueError("a caller's actions must be a set of names")
        if core := sorted(set(actions).intersection(ACTIONS)):
            raise Refused(500, "sp-portal-core-action", Written(     # the portal's own words
                f"the host names {', '.join(core)} in `Caller.actions`, and no action of the core is granted there"))
        object.__setattr__(self, "actions", frozenset(actions))
        if isinstance(self.writes, (str, bytes, Mapping)):
            raise ValueError("a caller's writes must be a set of names")
        writes = tuple(self.writes)
        if not all(isinstance(w, str) for w in writes):
            raise ValueError("a caller's writes must be a set of names")
        if unknown := sorted(set(writes).difference(HOST_WRITES)):
            raise Refused(500, "sp-portal-core-write", Written(
                f"the host names {', '.join(unknown)} in `Caller.writes`, and the names accepted there are "
                f"{', '.join(HOST_WRITES)}"))
        object.__setattr__(self, "writes", frozenset(writes))


def heaviest(states: list[str]) -> str:
    """The heaviest of `states` (`ok` when there is none)."""
    return max(states, key=weight, default="ok")


def weight(state: str) -> int:
    """The weight of `state` in `STATES` (an unknown word weighs as `unknown`)."""
    return _WEIGHT.get(state, _WEIGHT["unknown"])


@dataclass(frozen=True)
class Metric:
    """One number of the home screen: its label, the number as the panel read it, the words beside and under it, and
    where it came from. `bar` is `(state, count)` pairs drawn as one segmented bar; `waits` says a person is awaited.
    `unread`, why the number was not read, stands in its place."""

    label: str
    value: str
    unit: str = ""
    text: str = ""
    source: str = ""
    href: str = ""
    bar: tuple[tuple[str, int], ...] = ()
    waits: bool = False
    unread: str = ""


class Events(list):
    """`today`'s answer when its read left events out: `since` is the time it covers from."""

    since: str = ""


@dataclass(frozen=True)
class Event:
    """One thing that happened in the store: when (ISO, UTC), what, on which item and the state it left."""

    at: str
    title: str
    text: str = ""
    href: str = ""
    state: str = "unknown"

    def payload(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Link:
    """One entry of the side navigation: the panel's view it opens ("" is the first), its title and its icon."""

    view: str
    title: str
    icon: str


@dataclass(frozen=True)
class Summary:
    """One panel's state: the word, how many items wait for a person, one line of text, where it came from and the
    numbers the home screen shows for it. `overlap` is how many of `waiting` another panel already counts: a sum
    over panels takes it off, the panel's own screen keeps them. `partial` says something was not read, so `waiting` is
    a floor and zero is not "none"; `unset` says the panel is not set up in this project."""

    state: str
    waiting: int = 0
    text: str = ""
    source: str = ""
    reason: str = ""
    metrics: tuple[Metric, ...] = ()
    overlap: int = 0
    partial: bool = False
    unset: bool = False

    def __post_init__(self) -> None:
        if self.state not in STATES:
            raise ValueError(f"summary state must be one of {', '.join(STATES)}, not {self.state!r}")
        if self.waiting < 0:
            raise ValueError("summary waiting must be zero or more")

    def payload(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class InboxItem:
    """One thing waiting for a person: its panel, a stable id, a title, a line of `text`, the state and where the
    shell opens it.

    `action` is the primary action the home screen offers, `{"label", "write", "body"}` naming one of the
    panel's writes; the write itself still passes the role policy. `unread` says the item is something that was not
    read, not something that waits: it is listed, counted nowhere, carries no action and leaves its panel's summary
    `partial`; the panel leaves it out of `Summary.waiting`.
    """

    panel: str
    id: str
    title: str
    state: str = "attention"
    href: str = ""
    since: str = ""
    kind: str = ""
    text: str = ""
    action: Mapping[str, Any] = field(default_factory=dict)
    unread: bool = False

    def payload(self) -> dict[str, Any]:
        return {**asdict(self), "action": {} if self.unread else dict(self.action)}


@dataclass(frozen=True)
class SearchItem:
    """One item a panel offers to the search: its panel, a stable id, the title, where the shell opens it, a line of
    `text` and the word of its kind."""

    panel: str
    id: str
    title: str
    href: str = ""
    text: str = ""
    kind: str = ""

    def payload(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Search:
    """What a panel offers to the search: its items, and in `unread` the kinds it has not read, in its own words."""

    items: tuple[SearchItem, ...] = ()
    unread: tuple[str, ...] = ()


@dataclass(frozen=True)
class CardRow:
    """One row of a card of the home screen: its text, a state of `STATES`, where the shell opens it and a line of
    `detail`."""

    text: str
    state: str = "ok"
    href: str = ""
    detail: str = ""

    def __post_init__(self) -> None:
        if self.state not in STATES:
            raise ValueError(f"row state must be one of {', '.join(STATES)}, not {self.state!r}")

    def payload(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Card:
    """A card a panel gives the home screen: its title, its rows and, in `unread`, why something was not read. The shell
    draws it; nothing in it is markup."""

    title: str
    rows: tuple[CardRow, ...] = ()
    unread: str = ""


@dataclass(frozen=True)
class PortalContext:
    """What a panel may read about the request: the project root, its store, whether writes are off, the language the
    portal answers in and, under an embedding host, who is asking. An extension's panel gets no store, and only a panel
    of the core gets the `settings` and the `help` the extensions declare."""

    root: str
    project: str
    store: Any = None
    read_only: bool = False
    extras: Mapping[str, Any] = field(default_factory=dict)
    caller: Caller | None = None
    language: str = DEFAULT
    settings: Any = None
    help: Any = None


@dataclass(frozen=True)
class Action:
    """One named write of a panel: what runs on the JSON body and the role-policy action it is.

    An empty `action` is a write the role policy does not cover (configuration, deploy): the token, the Origin and
    `--read-only` still guard it, and an embedding host can grant it to nobody. `<extension>:<name>` is an action of an
    extension's own.

    `also` names the further actions the write itself checks, so the reads can say the person may not (`denied`), and
    `when` the ones it takes only with a field of the body: `{"project": "plan"}` for a form that links a project.
    `runs` names the verbs a write of the core calls: under a host the store takes those and no other, so a write that
    names none writes nothing there.

    `opens` is the name a host opens a write by when no action of the role policy covers it: `request` alone, on a write
    with an empty `action`."""

    run: Run
    action: str = "capture"
    also: tuple[str, ...] = ()
    when: Mapping[str, str] = field(default_factory=dict, hash=False)
    runs: tuple[str, ...] = ()
    opens: str = ""

    def needs(self, body: Mapping[str, Any]) -> tuple[str, ...]:
        """Every action this write takes with `body`, and the name it is opened by when it has no action."""
        return tuple(dict.fromkeys((self.action or self.opens, *self.also, *(a for name, a in self.when.items() if body.get(name)))))

    def __post_init__(self) -> None:
        object.__setattr__(self, "also", tuple(self.also))      # judged again on every write
        object.__setattr__(self, "runs", tuple(self.runs))
        if self.opens and (self.opens != REQUEST or self.action):
            raise ValueError(f"a write is opened by a name of its own only as `{REQUEST}`, with an empty action")
        for extra in (*self.also, *self.when.values()):
            if extra not in ACTIONS and not _OWN_ACTION.fullmatch(extra):
                raise ValueError(f"a write's further action must be one of {', '.join(ACTIONS)}, not {extra!r}")
        if self.action and self.action not in ACTIONS and not _OWN_ACTION.fullmatch(self.action):
            raise ValueError(f"a write's action must be empty, one of {', '.join(ACTIONS)} or an extension's own "
                             f"`<extension>:<name>`, not {self.action!r}")


class Panel:
    """A screen of the portal. Subclass it, set the class attributes and override what the panel answers."""

    id: str = ""
    title: str = ""
    section: str = "overview"
    order: int = 100
    #: The screen module, served at `/screens/<id>.js`: True is the one in `assets/portal/shell/screens/`; an
    #: extension's panel names its own file, by absolute path.
    screen: bool | Path = False
    #: The stylesheet of an extension's screen, by absolute path, served at `/screens/<id>.css`.
    style: Path | None = None
    #: Where the panel's data comes from, shown on every screen.
    source: str = ""
    #: The CLI command equivalent to the screen, shown on every screen.
    cli: str = ""
    #: The name of the panel's icon in the shell's set (`js/kit.js` `ICONS`).
    icon: str = "panel"
    #: The entries of the side navigation; empty is one entry with the panel's own title and icon.
    links: tuple[Link, ...] = ()

    def available(self, ctx: PortalContext) -> str | None:  # noqa: ARG002 — the context a subclass reads
        """Why the panel cannot work in this project, or None when it can."""
        return None

    def summary(self, ctx: PortalContext) -> Summary:  # noqa: ARG002
        return Summary("ok", source=self.source)

    def inbox(self, ctx: PortalContext) -> list[InboxItem]:  # noqa: ARG002
        return []

    def today(self, ctx: PortalContext) -> list[Event]:  # noqa: ARG002
        """What happened in the panel's front today, for the home screen."""
        return []

    def search(self, ctx: PortalContext) -> Search:  # noqa: ARG002
        """The items the panel lists for the search, from what it already holds: never a new read of its source."""
        return Search()

    def card(self, ctx: PortalContext) -> Card | None:  # noqa: ARG002
        """The panel's card of the home screen, or None for none."""
        return None

    def renew(self, ctx: PortalContext) -> None:
        """A person asked to read again: drop what an extension's panel keeps between reads. Quick, and reads nothing."""

    def reads(self) -> Mapping[str, Read]:
        """The named reads the server mounts under `/api/panels/<id>/<name>`."""
        return {}

    def writes(self) -> Mapping[str, Action]:
        """The named writes the server mounts under `POST /api/panels/<id>/<name>`."""
        return {}

    def describe(self) -> dict[str, Any]:
        """The panel's declaration for `/api/shell`."""
        return {
            "id": self.id,
            "title": self.title,
            "section": self.section,
            "order": self.order,
            "source": self.source,
            "cli": self.cli,
            "links": [asdict(link) for link in self.links or (Link("", self.title, self.icon),)],
            "reads": sorted(self.reads()),
            "writes": sorted(self.writes()),
            "screen": f"/screens/{self.id}.js" if self.screen else "",
        }


def check(panel: object, sections: tuple[str, ...] = SECTIONS) -> str | None:
    """Why `panel` breaks the contract, or None when it keeps it."""
    if not isinstance(panel, Panel):
        return f"{type(panel).__name__} is not a quenching.portal.panel.Panel"
    if not panel.id or not panel.id.replace("-", "").isalnum() or panel.id != panel.id.lower():
        return f"panel id {panel.id!r} must be lower-case letters, digits and dashes"
    if not panel.title:
        return f"panel {panel.id} has no title"
    if panel.section not in sections:
        return f"panel {panel.id}: section must be one of {', '.join(sections)}, not {panel.section!r}"
    return None


__all__ = [
    "ACTIONS", "SECTIONS", "STATES", "Action", "Caller", "Card", "CardRow", "Event", "InboxItem", "Link", "Metric",
    "NotSetUp", "Panel", "PortalContext", "Read", "Refused", "Request", "Run", "Search", "SearchItem", "Summary", "check", "heaviest", "weight",
]
