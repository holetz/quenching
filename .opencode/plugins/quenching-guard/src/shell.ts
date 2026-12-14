/**
 * Leitura de um comando de shell, portada de `guard-shell.py`: a passagem que tira comentários e
 * corpos de heredoc, o tokenizador (o `shlex` posix com pontuação), os segmentos e as chamadas
 * `git`/`gh`. Puro: não lê disco nem inicia processo.
 */
import { basename, isAbsolute, join } from "node:path"
import { homedir } from "node:os"

const ASSIGNMENT = /^[A-Za-z_][A-Za-z0-9_]*=/
const HEREDOC = /<<-?[ \t]*(\\?)(['"]?)([A-Za-z_][A-Za-z0-9_]*)\2/y
const PREFIXES = ["then", "do", "else", "elif", "if", "!", "{", "time", "sudo", "env", "nohup",
  "command", "exec", "while", "until"]
/** Representa o CR que o `\` escapa na leitura separada: não é espaço. */
export const CR_MARK = "\x01"
export const SEPARATORS = ";&|()\n"
const PUNCTUATION = new Set(SEPARATORS + "<>")
const GLOBAL_VALUE_OPTIONS = ["-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix",
  "--config-env"]

/**
 * O comando sem comentários, corpos de heredoc e continuações de linha, numa de duas leituras do CR.
 * Por padrão `igncr`: todo CR é removido, então `\`+CRLF é continuação. Com `split`, o bash do Linux:
 * todo CR (cru, colado a uma palavra ou escapado por `\`) é um caractere literal da palavra (aqui o
 * `CR_MARK`, nunca branco) e um LF depois dele termina o comando.
 */
export function stripNoise(command: string, split = false): string {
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
      HEREDOC.lastIndex = index
      const found = HEREDOC.exec(command)
      if (found && (index === 0 || command[index - 1] !== "<")) {
        // o bash leva o CR colado à palavra como parte do delimitador (`<<EOF\r` fecha em `EOF\r`):
        // a abertura e a linha de fechamento carregam o mesmo marcador em cada leitura
        let end = index + found[0].length
        while (command.startsWith(CR_MARK, end)) end += 1
        pending.push(found[3] + command.slice(index + found[0].length, end))
        out.push(command.slice(index, end))
        index = end
        continue
      }
    }
    out.push(char)
    index += 1
    if (char === "\n" && pending.length) {
      for (const delimiter of pending) {
        let closed = false
        const start = index
        while (index < command.length) {
          let end = command.indexOf("\n", index)
          end = end < 0 ? command.length : end
          const line = command.slice(index, end)
          index = end + 1
          if (line.trim() === delimiter) {
            closed = true
            break
          }
        }
        // pior caso: um heredoc que nunca fecha também tem as linhas engolidas julgadas
        if (!closed) out.push(stripNoise(command.slice(start), split))
      }
      pending = []
    }
  }
  return out.join("")
}

/** Tokeniza como `shlex` posix com pontuação; lança em aspas abertas (o chamador abre). */
export function tokensOf(command: string, split = false): string[] {
  const text = stripNoise(command, split)
  const tokens: string[] = []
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
      if (c === "'") {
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
