import { readdirSync, readFileSync, readlinkSync, realpathSync, statSync } from "node:fs"
import { basename, dirname, join, resolve } from "node:path"

/**
 * O caminho real, como o `os.path.realpath` do motor Python: o do ancestral mais fundo que existe, com
 * o resto acrescentado; um link para o que ainda não existe é seguido.
 */
export function realPath(path: string, followed = 0): string {
  let head = resolve(path)
  const tail: string[] = []
  for (;;) {
    try {
      return join(realpathSync(head), ...tail.reverse())
    } catch {
      // não existe: ou é um link quebrado, ou quem responde é o pai
    }
    const parent = dirname(head)
    if (parent === head) return resolve(path)
    // o teto corta um ciclo de links
    if (followed < 40) {
      try {
        const target = readlinkSync(head)
        return realPath(join(resolve(realPath(parent, followed + 1), target), ...tail.reverse()), followed + 1)
      } catch {
        // não é um link
      }
    }
    tail.push(basename(head))
    head = parent
  }
}

/**
 * Tudo o que o motor lê do disco passa por aqui, para o teste contar as leituras: um comando sem
 * casamento não pode tocar o sistema de arquivos.
 */
export interface Probe {
  /** O texto do arquivo, ou null quando não há como ler. */
  read(path: string): string | null
  /** O mtime em ms, ou null quando o arquivo não existe. */
  stamp(path: string): number | null
  /** Se o caminho existe (arquivo ou diretório). */
  exists(path: string): boolean
  isFile(path: string): boolean
  /** Os nomes de um diretório, ou null quando não há como listar. Ausente: nenhuma listagem. */
  list?(path: string): string[] | null
}

export const disk: Probe = {
  read(path) {
    try {
      return readFileSync(path, "utf-8")
    } catch {
      return null
    }
  },
  stamp(path) {
    try {
      return statSync(path).mtimeMs
    } catch {
      return null
    }
  },
  exists(path) {
    try {
      statSync(path)
      return true
    } catch {
      return false
    }
  },
  isFile(path) {
    try {
      return statSync(path).isFile()
    } catch {
      return false
    }
  },
  list(path) {
    try {
      return readdirSync(path)
    } catch {
      return null
    }
  },
}
