/**
 * Leitura de um comando de shell, portada de `guard-shell.py`: a passagem que tira comentários e
 * corpos de heredoc, o tokenizador (o `shlex` posix com pontuação), os segmentos e as chamadas
 * `git`/`gh`. Puro: não lê disco nem inicia processo.
 */
import { basename, isAbsolute, join } from "node:path"
import { homedir } from "node:os"

const ASSIGNMENT = /^[A-Za-z_][A-Za-z0-9_]*=/
const HEREDOC = /<<-?[ \t]*(\\?)(['"]?)([A-Za-z_][A-Za-z0-9_]*)\2/y // o fallback de `heredocAt`
const METACHARACTERS = " \t\n;&|<>()" // o que termina a palavra do delimitador no bash
const PREFIXES = ["then", "do", "else", "elif", "if", "!", "{", "time", "sudo", "env", "nohup",
  "command", "exec", "while", "until"]
/** Representa o CR que o `\` escapa na leitura separada: não é espaço. */
export const CR_MARK = "\x01"
export const SEPARATORS = ";&|()\n"
const PUNCTUATION = new Set(SEPARATORS + "<>")
const GLOBAL_VALUE_OPTIONS = ["-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix",
  "--config-env"]

/**
 * `[fim, delimitador]` do heredoc aberto pelo `<<` em `index`, ou null. O delimitador é a palavra do
 * bash: até o próximo metacaractere sem aspas, aspas e `\` removidos, com o marcador do CR colado a
 * ela (`<<EOF\r` fecha em `EOF\r` na leitura do Linux). Uma palavra que começa por dígito não abre
 * nada, então `$((1<<2))` segue aritmética.
 */
function heredocAt(command: string, index: number): [number, string] | null {
  if (!command.startsWith("<<", index) || (index > 0 && command[index - 1] === "<") || command.startsWith("<", index + 2)) {
    return null
  }
  let position = command.startsWith("-", index + 2) ? index + 3 : index + 2
  while (position < command.length && " \t".includes(command[position])) position += 1
  const start = position
  let word = ""
  while (position < command.length && !METACHARACTERS.includes(command[position])) {
    const char = command[position]
    if (char === "\\") {
      if (command.startsWith("\n", position + 1)) {
        position += 2
        continue
      }
      word += command.slice(position + 1, position + 2)
      position += 2
    } else if (char === "'" || char === '"') {
      const close = command.indexOf(char, position + 1)
      if (close < 0) return null
      word += command.slice(position + 1, close)
      position = close + 1
    } else {
      word += char
      position += 1
    }
  }
  if (position === start || /[0-9]/.test(command[start])) return null
  return [position, word]
}

/** A abertura como lida antes da palavra do bash: o fallback quando `heredocAt` lança. */
function legacyHeredocAt(command: string, index: number): [number, string] | null {
  HEREDOC.lastIndex = index
  const found = HEREDOC.exec(command)
  if (!found || (index > 0 && command[index - 1] === "<")) return null
  let end = index + found[0].length
  while (command.startsWith(CR_MARK, end)) end += 1
  return [end, found[3] + command.slice(index + found[0].length, end)]
}

/**
 * `[fim, palavra]` da aspa ANSI-C `$'...'` em `index`, ou null quando ela nunca fecha: `\` escapa o
 * caractere seguinte, então `$'it\'s'` é a palavra `it's`.
 */
function ansiQuote(command: string, index: number): [number, string] | null {
  let end = index + 2
  let word = ""
  while (end < command.length && command[end] !== "'") {
    if (command[end] === "\\" && end + 1 < command.length) {
      const following = command[end + 1]
      word += "'\\\"".includes(following) ? following : command.slice(end, end + 2)
      end += 2
    } else {
      word += command[end]
      end += 1
    }
  }
  return end < command.length ? [end + 1, word] : null
}

/** As partes novas, chamadas por este objeto para um teste poder trocar uma por outra que lança. */
export const parts = {
  heredocAt,
  tolerantTokens: (command: string, split: boolean, ansi = false, mode: Mode = {}): string[] =>
    tolerantTokens(command, split, ansi, mode),
  prefixTokens: (command: string, split: boolean, ansi = false, mode: Mode = {}): string[] =>
    prefixTokens(command, split, ansi, mode),
}

/** As leituras de apoio da passagem: `inline`, `deferred` e `paren` (ver `stripNoise`). */
export interface Mode {
  inline?: boolean
  deferred?: boolean
  paren?: boolean
}

function opener(command: string, index: number): [number, string] | null {
  try {
    const found: unknown = parts.heredocAt(command, index)
    if (found === null) return null
    if (Array.isArray(found) && found.length === 2 && Number.isInteger(found[0]) && typeof found[1] === "string") {
      return [found[0], found[1]]
    }
  } catch {
    // a leitura nova do delimitador que falha descarta só ela
  }
  return legacyHeredocAt(command, index) // como a que devolve algo que não seja o par dela
}

/**
 * O comando sem comentários, corpos de heredoc e continuações de linha, numa de duas leituras do CR.
 * Por padrão `igncr`: todo CR é removido, então `\`+CRLF é continuação. Com `split`, o bash do Linux:
 * todo CR (cru, colado a uma palavra ou escapado por `\`) é um caractere literal da palavra (aqui o
 * `CR_MARK`, nunca branco) e um LF depois dele termina o comando. Um heredoc que nunca fecha engole o
 * resto, como o bash lê; o texto engolido vai para `tails`, uma leitura à parte que o chamador julga.
 * Com `ansi`, um `$'...'` é lido como a aspa ANSI-C do bash (`\'` não a fecha) e reescrito como uma
 * palavra entre aspas simples. Com `inline`, um heredoc que nunca fecha não engole nada: as linhas dele
 * ficam no texto, lidas como comandos. Com `deferred`, os corpos começam na primeira quebra de linha
 * fora de aspas, como o bash lê, nunca numa quebra dentro de uma aspa aberta na linha do `<<`. Com
 * `paren`, a linha que é o delimitador seguido de `)` também fecha o corpo, como o bash 5.2 lê `EOF)`
 * num `$(...)`.
 */
export function stripNoise(command: string, split = false, tails?: string[], ansi = false, mode: Mode = {}): string {
  command = command.replaceAll("\r", split ? CR_MARK : "")
  const out: string[] = []
  let quote: string | null = null
  let pending: string[] = []
  let substitution = false
  let index = 0
  while (index < command.length) {
    const char = command[index]
    if (char === "\\" && quote !== "'") {
      if (index + 1 >= command.length) {
        index += 1 // um `\` solto no fim termina o comando: não pode falhar a leitura e esconder o que vem antes
      } else if (command[index + 1] === "\n") {
        index += 2
      } else {
        out.push(command.slice(index, index + 2))
        index += 2
      }
      continue
    }
    if (ansi && quote === null && command.startsWith("$'", index)) {
      const found = ansiQuote(command, index)
      if (found) {
        out.push("'" + found[1].replaceAll("'", "'\\''") + "'")
        index = found[0]
        continue
      }
    }
    if (quote) {
      if (char === quote) {
        quote = null
        substitution = false
      } else if (quote === '"' && command.startsWith("$(", index)) {
        substitution = true
      }
    } else if (char === "'" || char === '"') {
      quote = char
    } else if (char === "#" && (index === 0 || " \t\n;&|(".includes(command[index - 1]))) {
      const end = command.indexOf("\n", index)
      index = end < 0 ? command.length : end
      continue
    }
    if (char === "<" && (quote === null || (quote === '"' && substitution))) {
      const found = opener(command, index)
      if (found) {
        pending.push(found[1])
        out.push(command.slice(index, found[0]))
        index = found[0]
        continue
      }
    }
    out.push(char)
    index += 1
    if (char === "\n" && pending.length && !(mode.deferred && quote && !(quote === '"' && substitution))) {
      for (const delimiter of pending) {
        let closed = false
        const start = index
        while (index < command.length) {
          let end = command.indexOf("\n", index)
          end = end < 0 ? command.length : end
          const line = command.slice(index, end)
          index = end + 1
          const trimmed = line.trim()
          if (trimmed === delimiter || (mode.paren && trimmed.startsWith(delimiter + ")"))) {
            closed = true
            if (mode.paren && trimmed !== delimiter) index = end - line.length + line.indexOf(delimiter) + delimiter.length
            break
          }
        }
        if (!closed && mode.inline) {
          index = start
          break
        }
        if (!closed && tails && start < command.length) tails.push(command.slice(start))
      }
      pending = []
    }
  }
  return out.join("")
}

/**
 * Tokeniza como `shlex` posix com pontuação; lança em aspas abertas (o chamador abre). `literal` lê
 * aspas e `\` como caracteres comuns, o que nunca lança.
 * Os tokens vão para `tokens`, que guarda os lidos antes de uma falha.
 */
export function lex(text: string, literal = false, tokens: string[] = []): string[] {
  let index = 0
  while (index < text.length) {
    const char = text[index]
    if (" \t\r".includes(char)) {
      index += 1
      continue
    }
    if (PUNCTUATION.has(char)) {
      let end = index
      while (end < text.length && PUNCTUATION.has(text[end])) end += 1
      tokens.push(text.slice(index, end))
      index = end
      continue
    }
    let word = ""
    while (index < text.length) {
      const c = text[index]
      if (" \t\r".includes(c) || PUNCTUATION.has(c)) break
      if (literal) {
        word += c
        index += 1
      } else if (c === "'") {
        const end = text.indexOf("'", index + 1)
        if (end < 0) throw new Error("no closing quotation")
        word += text.slice(index + 1, end)
        index = end + 1
      } else if (c === '"') {
        index += 1
        for (;;) {
          if (index >= text.length) throw new Error("no closing quotation")
          const d = text[index]
          if (d === '"') {
            index += 1
            break
          }
          if (d === "\\") {
            if (index + 1 >= text.length) throw new Error("no closing quotation")
            const next = text[index + 1]
            word += next === '"' || next === "\\" ? next : "\\" + next
            index += 2
          } else {
            word += d
            index += 1
          }
        }
      } else if (c === "\\") {
        if (index + 1 >= text.length) throw new Error("no escaped character")
        word += text[index + 1]
        index += 2
      } else {
        word += c
        index += 1
      }
    }
    tokens.push(word)
  }
  return tokens
}

export function tokensOf(command: string, split = false, tails?: string[], ansi = false, mode: Mode = {}): string[] {
  return lex(stripNoise(command, split, tails, ansi, mode))
}

/**
 * Os tokens de um comando que não tokeniza inteiro, uma linha lógica por vez (continuações juntadas,
 * corpos de heredoc que fecham removidos): a linha que ainda falha lê aspas e `\` como caracteres comuns.
 */
function tolerantTokens(command: string, split = false, ansi = false, mode: Mode = {}): string[] {
  const tokens: string[] = []
  for (const line of stripNoise(command, split, undefined, ansi, mode).split("\n")) {
    let found: string[]
    try {
      found = lex(line)
    } catch {
      found = lex(line, true)
    }
    tokens.push(...found, "\n")
  }
  return tokens
}

/**
 * Os tokens que uma leitura que não tokeniza dá antes da palavra em que falha: o que precede uma aspa
 * aberta, sem quebrar linhas e sem aspas literais, à parte de `tolerantTokens`.
 */
function prefixTokens(command: string, split = false, ansi = false, mode: Mode = {}): string[] {
  const tokens: string[] = []
  const text = stripNoise(command, split, undefined, ansi, mode)
  try {
    lex(text, false, tokens)
  } catch {
    // os tokens antes da palavra que falha ficam
  }
  return tokens
}

const within = (word: string, set: string): boolean => [...word].every((c) => set.includes(c))
const touches = (word: string, set: string): boolean => [...word].some((c) => set.includes(c))

export const isSeparator = (token: string): boolean => token.length > 0 && within(token, SEPARATORS)

export function segments(tokens: string[]): string[][] {
  const found: string[][] = [[]]
  for (const token of tokens) {
    if (isSeparator(token)) found.push([])
    else found[found.length - 1].push(token)
  }
  return found.filter((words) => words.length > 0)
}

/** O segmento a partir do programa: atribuições, palavras-chave e invólucros pulados. */
export function commandWords(input: string[]): string[] {
  let words = input
  while (words.length) {
    const head = words[0]
    if (ASSIGNMENT.test(head) || PREFIXES.includes(head)) {
      words = words.slice(1)
    } else if (head === "timeout") {
      words = words.slice(1)
      while (words.length && words[0].startsWith("-")) {
        words = ["-s", "-k", "--signal", "--kill-after"].includes(words[0]) ? words.slice(2) : words.slice(1)
      }
      words = words.slice(1)
    } else {
      break
    }
  }
  return words
}

/** As palavras do segmento, cada redirecionamento solto com o descritor e o alvo. */
export function withoutRedirects(words: string[]): string[] {
  const kept: string[] = []
  let skip = false
  for (const word of words) {
    if (word && within(word, "<>&|") && touches(word, "<>")) {
      if (kept.length && /^\d+$/.test(kept[kept.length - 1])) kept.pop()
      skip = true
    } else if (skip) {
      skip = false
    } else {
      kept.push(word)
    }
  }
  return kept
}

export interface GitCall {
  subcommand: string
  args: string[]
  directory: string | null
}

/** O diretório depois de `cd target`, ou null quando o texto não o revela. */
export function moved(directory: string | null, target: string): string | null {
  if (target.includes("$") || target.includes("`") || target === "-") return null
  const expanded = target === "~" || target.startsWith("~/") ? join(homedir(), target.slice(1)) : target
  if (isAbsolute(expanded)) return expanded
  return directory === null ? null : join(directory, expanded)
}

export function gitCall(words: string[], directory: string | null): GitCall | null {
  if (!words.length || basename(words[0]) !== "git") return null
  let rest = words.slice(1)
  let where = directory
  while (rest.length && rest[0].startsWith("-")) {
    if (GLOBAL_VALUE_OPTIONS.includes(rest[0])) {
      if (rest[0] === "-C" && rest.length > 1) where = moved(where, rest[1])
      rest = rest.slice(2)
    } else {
      rest = rest.slice(1)
    }
  }
  return rest.length ? { subcommand: rest[0], args: rest.slice(1), directory: where } : null
}

/** As palavras depois de `gh`, sem `-R`/`--repo`, ou null. */
export function ghCall(words: string[]): string[] | null {
  if (!words.length || basename(words[0]) !== "gh") return null
  let rest = words.slice(1)
  const kept: string[] = []
  while (rest.length) {
    if (rest[0] === "-R" || rest[0] === "--repo") rest = rest.slice(2)
    else if (rest[0].startsWith("--repo=") || rest[0].startsWith("-R")) rest = rest.slice(1)
    else {
      kept.push(rest[0])
      rest = rest.slice(1)
    }
  }
  return kept
}

/** As palavras depois de `az repos pr` de uma chamada `az repos pr <subcomando>`, ou null. A chamada é `az repos pr`
 * quando QUALQUER posição depois de `az` tem `repos` seguido de `pr`: uma opção global (`--only-show-errors`,
 * `-o json`, `--query repos`) pode estar no meio e o valor dela pode ser a palavra `repos`, o que lê a chamada
 * pelo pior caso. */
export function azCall(words: string[]): string[] | null {
  if (words.length < 4 || basename(words[0]) !== "az") return null
  for (let index = 1; index < words.length - 2; index++) {
    if (words[index] === "repos" && words[index + 1] === "pr") return words.slice(index + 1)
  }
  return null
}

/** O valor de `--long x`, `--long=x`, `-s x` ou `-sx`; vale o último. */
export function optionValue(args: string[], long: string, short: string): string | null {
  let value: string | null = null
  args.forEach((arg, index) => {
    if (arg === long || arg === short) value = index + 1 < args.length ? args[index + 1] : null
    else if (arg.startsWith(long + "=")) value = arg.slice(long.length + 1)
    else if (arg.startsWith(short) && !arg.startsWith("--") && arg.length > short.length) {
      value = arg.slice(short.length).replace(/^=+/, "")
    }
  })
  return value
}
