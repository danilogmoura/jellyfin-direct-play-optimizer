# Legendas PT-BR no Jellyfin — Guia de Formato e Seleção Automática

> Baseado na documentação oficial do Jellyfin e no setup validado no servidor Oracle (danjellybox).

---

## 🏆 Formato recomendado

```
NomeDoFilme (2025)/
├── NomeDoFilme (2025).mp4
└── NomeDoFilme (2025).pt.default.srt    ← o ideal
```

| Aspecto | Recomendação | Por quê |
| --------- | -------------- | --------- |
| **Extensão** | `.srt` | Texto puro = direct play no navegador, sem ffmpeg/transcode |
| **Código de idioma** | `.pt` | O Jellyfin grava internamente como `por`, casando com a preferência dos usuários |
| **Flag mágica** | `.default` no nome | Marca `IsDefault=true`; desempata a seleção automática (ordem: externa → default → idioma) |
| **Encoding** | UTF-8 | Evita caracteres quebrados (acentuação) |
| **Combinação ideal** | `nome.pt.default.srt` | Detecta + auto-seleciona |

---

## 📖 Convenção de nomes (documentação oficial)

Legendas externas são adicionadas como arquivos "sidecar" ao lado do vídeo, usando
sufixos no nome: **mesmo nome-base do vídeo + código de idioma + flags opcionais**.

```txt
Movies
└── Film (1986)
    ├── Film.mkv
    ├── Film.default.srt              # legenda padrão (auto)
    ├── Film.en.forced.ass            # forçada, inglês
    ├── Film.en.sdh.srt               # audiodescrição/surdos
    └── Film.Portuguese Commentary.pt.mp3
```

### Flags especiais reconhecidas

| Tipo | Flag(s) |
| ------ | --------- |
| Padrão (Default) | `default` |
| Forçada (Forced) | `forced`, `foreign` |
| Deficiência auditiva (SDH/CC) | `sdh`, `cc`, `hi` |

> ⚠️ Cuidado: `hi` sozinho é interpretado como idioma **Hindi** (colisão confirmada no
código-fonte). Para "hearing impaired", coloque um código de idioma reconhecível **antes**
do `hi`, ex.: `filme.pt.hi.srt` ou `filme.en.hi.srt`. O parser lê os sufixos de trás para
frente: se já houver um idioma definido, `hi` vira flag de deficiência auditiva; caso
contrário, resolve como Hindi.

---

## 🔤 Formatos de legenda: qual usar

| Formato | Tipo | Direct play no navegador? | Recomendação |
| --------- | ------ | --------------------------- | -------------- |
| **SRT** | texto | ✅ Sim, instantâneo | ⭐ **Use este** |
| VTT | texto | ✅ Sim | Alternativa ok |
| ASS/SSA | texto estilizado | ⚠️ Pode forçar burn-in | Evite para web |
| PGS / VobSub | imagem | ❌ Força transcode | **Evite** |

**Por que evitar PGS/VobSub (legendas de Blu-ray):** quando só existe legenda embutida de
imagem, o Jellyfin roda ffmpeg para extraí-la (~10s de "fetching additional data") e, no
navegador, isso pode forçar transcodificação de vídeo (libx264) — caro num servidor com CPU fraca.

---

## ⚙️ Configurações necessárias no servidor

Para a legenda iniciar automaticamente, três coisas precisam estar alinhadas:

### 1. Preferência do usuário (UI → Configurações → Reprodução)

- **Idioma de legenda preferido:** Português (`por`)
- **Modo de legenda:** **"Sempre mostrar"** (*Always*, valor `1`)

  Valores do enum `SubtitlePlaybackMode` (Jellyfin 12.x — verificados no código-fonte):

  | Valor | Nome | Significado |
  | ------- | ------ | ----------- |
  | `0` | Default | só auto-seleciona se a trilha tiver flag `default` ou casar o idioma preferido |
  | `1` | **Always** | sempre mostra a melhor candidata ← use este |
  | `2` | OnlyForced | somente legendas forçadas |
  | `3` | None | nunca mostra legenda |
  | `4` | Smart | mostra apenas quando o áudio está em idioma diferente |

  > ⚠️ Em versões antigas do Jellyfin não existia `Smart`; confira na sua versão antes de
  > ajustar via API/banco. Na UI, o rótulo em PT é "Sempre mostrar".

### 2. Configuração da biblioteca (UI → Bibliotecas → editar → Legendas)

- **AllowEmbeddedSubtitles:** `AllowText` (ignora PGS embutido, evita transcode)
- **SkipSubtitlesIfEmbeddedSubtitlesPresent:** conforme estratégia
  - `true` = ignora legenda embutida quando existe (usa só a externa)
  - `false` = usa embutida se não houver externa

### 3. Coerência de código de idioma

O Jellyfin trata `por` e `pt-br` como códigos **diferentes**:

- `filme.pt.srt`     → gravado como **`por`**
- `filme.pt-BR.srt`  → gravado como **`pt-br`**

Se a preferência do usuário é `por`, as legendas `.pt` (→ `por`) iniciam automaticamente. Uma
`.pt-BR` (→ `pt-br`) só é escolhida se o idioma preferido incluir `pt-br` — e, entre duas
candidatas do mesmo idioma, o servidor prefere a marcada como `default`
(preferências com variante listam `[pt-br, por]`, então uma `.pt` ainda atende como fallback).
**Padronize em um único sufixo** (recomendado: `.pt`).

---

## 🔧 Como o servidor processa isso (código-fonte, 12.x)

Não é só convenção de nomes — o comportamento está implementado assim:

- **Parsing dos sidecars** (`Emby.Naming/ExternalFiles/ExternalPathParser.cs`): percorre os
  sufixos do nome de trás para frente; `default` → `IsDefault=true`; `forced`/`foreign` →
  `IsForced=true`; `sdh`/`cc`/`hi` → `IsHearingImpaired=true`; o slice restante que resolver
  como idioma vira o código de língua (3 letras, ex. `por`). O que não for reconhecido vira título.
- **Filtro de embutidas por biblioteca** (`MediaBrowser.Providers/MediaInfo/FFProbeVideoInfo.cs`):
  com `AllowEmbeddedSubtitles=AllowText`, o servidor **remove** streams de legenda que sejam
  de imagem (PGS/VobSub/DVB/XSub) e não externas — por isso PGS some da listagem e evita o
  custo de extração/transcode.
- **Seleção automática** (`MediaStreamSelector.GetDefaultSubtitleStreamIndex`): a ordem de
  prioridade é `IsExternal` → `IsDefault` → idioma preferido não-forçada → idioma preferido
  forçada → rank do idioma. Daí a importância do `.default`: ele desempata entre duas trilhas
  do mesmo idioma.
- **Extração sob demanda**: com `EnableSubtitleExtraction=true` (encoding.xml), o servidor roda
  ffmpeg para extrair legenda embutida — o atraso de ~10s citado acima.

---

## 🤖 Como o optimizer (`jellyfin_direct_play_optimizer.py`) trata legendas

Regras implementadas no script, ao converter um vídeo:

1. **Só legendas de texto são extraídas** — codecs em `TEXT_SUBTITLE_CODECS`
   (`subrip/srt/mov_text/ass/ssa/webvtt/tx3g`). PGS/VobSub/DVB/XSub nunca viram sidecar;
   a decisão sobre elas é reencode/remux (condição `image_subtitles` no audit).
2. **Português — o filtro atual já aceita todas as variantes e isso é mantido.** Hoje o script
   considera PT qualquer stream cujo idioma normalizado esteja em `pt`, `pt-br`, `pt_pt`/`pt-pt`,
   `por`, `pob` ou `portuguese`. Nenhuma variante deixa de ser reconhecida. A organização nova é:
   quando há **várias** trilhas PT no arquivo, extrai-se **uma só**, pela ordem de preferência
   `pt-br` → `pt-pt` → `pt` → `por` → `portuguese` (dentro da mesma variante, vale a ordem dos
   streams no contêiner). As demais variantes PT não são rejeitadas como inválidas — apenas não
   são duplicadas na saída.
3. **Inglês:** se existir trilha EN de texto (`en`, `en-us`, `en-gb`, `eng`), ela também é
   extraída como **`.en.srt`**, em adição ao PT (não no lugar dele). Sem `.default` — fica
   como opção secundária.
4. **Precedência embutida × sidecar (regra do projeto):** quando o vídeo tem trilha de texto
   PT/EN **e** existe arquivo `.srt` do mesmo idioma na pasta de origem, vale a **extraída do
   vídeo**; o sidecar daquele idioma é ignorado (fica onde está). Para idiomas sem equivalente
   embutido extraível — inclusive quando a embutida era PGS/imagem — o **arquivo do disco é
   usado e MOVIDO** para `DirectPlay/` junto do vídeo (a pasta fonte fica sem ele; nada mais é
   copiado). Sidecars forçados ou de idioma extra sempre são movidos.
5. **Forçadas são sempre extraídas**, mesmo em idioma que não seja PT nem EN, com o código ISO
   real no nome (`ja.forced`, `ko.forced`…) via `ISO_LANGUAGE_CODES` — nunca mais `und`.
6. **Flag `.default`: emitida na trilha PT principal.** A PT não-forçada sai como
   `nome.pt.default.srt`; forçadas mantêm `.forced` (têm precedência no nome). Sidecars
   existentes com `default` no nome são aceitos pela política de movimento.
7. **Sincronização centralizada:** toda legenda que pousa no destino — extraída do vídeo ou
   movida do disco — é sincronizada **uma única vez** pelo ffsubsync contra o vídeo-fonte, após
   a conversão bem-sucedida (`sync_destination_subtitles`). Falha de sync em uma legenda não
   interrompe nada: ela fica como está.
8. **Colisão de nomes:** se dois arquivos gerariam o mesmo destino, o segundo ganha sufixo
   numérico (`.pt.srt` → `.pt.1.srt`) — por isso existem casos como `.pt.7.srt` no acervo.
   Números não são reconhecidos como flag nem idioma; o Jellyfin os trata como título vazio,
   então o idioma continua funcionando. Com os códigos ISO reais nas forçadas, colisões entre
   idiomas diferentes deixam de ocorrer.

> Estado: itens 1–8 implementados no script e validados por oráculo em 2026-12-21 — inclusive
> a escolha PT única por prioridade (`pt-br → pt-pt → pt → por → portuguese`, definida em
> `PORTUGUESE_PRIORITY`), a precedência embed > sidecar com movimento do arquivo, e a sync
> unificada no destino.

### ⚠️ Caso específico: legendas `.forced` de idioma estrangeiro

**Cadeia do bug (código atual):**

1. `subtitle_suffix()` → `normalized_language()` → `LANGUAGE_CODES.get(código, ...)`.
2. `LANGUAGE_CODES` só contém entradas PT/EN. Qualquer outro idioma cai no fallback:
   - código de **3 letras** (`jpn`, `kor`) → escapa por acaso e mantém o próprio código;
   - código de **2 letras** (`ja`, `ko`) → falha no `fullmatch(r"[a-z]{3}")` → vira `und`;
   - idioma ausente no container → `und` (correto neste caso).
3. O arquivo sai como `filme.und.forced.srt` para uma legenda que é, de fato, japonesa.

**O que o Jellyfin faz com `und`:** não ignora — `und` resolve via `FindLanguageInfo` como o
idioma real **Undefined**. A legenda carrega, mas aparece na UI como "Indefinido - Forçado"
e nunca casa com preferência `por`/`en`. Pior: duas forçadas estrangeiras diferentes (ex.:
`ja` e `ko`, ambas virando `und`) colidem no mesmo destino e a segunda ganha sufixo numérico
(`und.forced.1.srt`), perdendo de vez qualquer rastro do idioma.

**Correção planejada:**

| Situação | Hoje | Correto |
| ---------- | ------ | --------- |
| Forçada PT/EN | ✅ `filme.pt.forced.srt` | mantém |
| Forçada `ja`/`jpn` | ❌ `filme.und.forced.srt` | `filme.ja.forced.srt` |
| Forçada `kor` | ⚠️ `filme.kor.forced.srt` (3 letras escapa) | `filme.ko.forced.srt` (consistente) |
| Duas forçadas estrangeiras | ❌ colidem → `und.forced.1.srt` | códigos distintos, sem colisão |
| Forçada sem idioma legítimo | ✅ `und.forced.srt` | mantém (só quando realmente `und`) |

Implementação: nova tabela `ISO_LANGUAGE_CODES` (3→2 letras: `jpn→ja`, `kor→ko`, `zho/chi→zh`,
`fra/fre→fr`, `deu/ger→de`, `spa→es`, `ita→it`, `rus→ru`, `por→pt`, `eng→en`, `nld/dut→nl`,
`pol→pl`, `tur→tr`, `heb→he`, `ara→ar`, `hin→hi`, `ind→id`, `vie→vi`, `tha→th`, `ukr→uk`,
`ces/cze→cs`, `swe→sv`, `nor→no`, `dan→da`, `fin→fi`, `ell/gre→el`, `hun→hu`, `ron/rum→ro`,
`bul→bg`, `fas/per→fa`, `urd→ur`, `ben→bn`, `tam→ta`, `tel→te`, `msa→ms`…) usada por
`normalized_language()`: se o código normalizado existir na tabela ou já tiver 2 letras,
usa-o; senão mantém 3 letras; `und` só quando o container realmente não tem idioma.
Com isso, forçadas de idiomas diferentes produzem nomes diferentes (`ja.forced` vs
`ko.forced`) e a colisão numérica do item 6 deixa de apagar o idioma.

---

## 🔄 Sincronização temporal de legendas (`sync_subtitles.py`)

Para legendar **dessincronizada** (offset global ou diferença de FPS), o repo inclui um
processador baseado no **ffsubsync** — o mesmo motor que o Bazarr usa na etapa de
sincronização pós-download. Ele analisa o áudio do vídeo (detecção de fala) e reescreve os
timestamps do `.srt` sidecar para casarem com o vídeo.

Executar **no host de preparação**, não no servidor: precisa de ffmpeg no PATH, e decodifica
o áudio de cada vídeo (rápido, mas é trabalho de CPU).

### Onde está o ffsubsync (sem caminhos fixos)

Os scripts localizam o binário nesta ordem, sempre por ambiente — nada é hardcoded:

1. `FFSUBSYNC_PATH` — caminho exato do executável;
2. `FFSUBSYNC_DIR` — pasta contendo `ffsubsync.exe` / `ffs.exe`;
3. `ffsubsync` / `ffs` no PATH;
4. módulo Python (`pip install ffsubsync`).

Para instalar o binário portátil da release oficial em `tools/ffsubsync/` (Windows/Linux/macOS,
com verificação SHA-256):

```powershell
python scripts/setup_ffsubsync.py
# depois aponte, conforme ele imprimirir, ex.:
$env:FFSUBSYNC_PATH = "<repo>\tools\ffsubsync\bin\ffsubsync.exe"
```

### Durante o processamento do optimizer (recomendado)

A sincronização roda **dentro do pipeline**: ao extrair as legendas de um vídeo, o optimizer
já alinha cada sidecar contra o próprio arquivo de origem (mesmo conteúdo, referência mais
fiável que o MP4 re-codificado). Falha de sync não interrompe a conversão — a legenda fica
como extraída.

```powershell
python jellyfin_direct_play_optimizer.py <raiz-da-midia> --sync-subtitles
```

### Em lote, sobre uma biblioteca já pronta

```powershell
# 1. Ver o que seria sincronizado (não altera nada):
python sync_subtitles.py <raiz-da-midia> --dry-run

# 2. Aplicar só PT/EN:
python sync_subtitles.py <raiz-da-midia> --langs pt,en

# 3. Casos difíceis (drift grande / framerate incomum / cortes no meio):
python sync_subtitles.py <raiz-da-midia> --max-offset-seconds 300 --gss
python sync_subtitles.py <raiz-da-midia> --split-penalty 10   # breaks no meio do arquivo
```

Comportamento:

- Percorre recursivamente a raiz, pareando cada vídeo com seus sidecars `.<lang>...*.srt`
  (inclui `.pt.default.srt`, `.ja.forced.srt`, `filme.srt` sem idioma); ignora backups próprios.
- Cada legenda sincronizada substitui a original **no mesmo nome** (a convenção do Jellyfin é
  mantida); a versão antiga fica salva como `nome.synced.AAAAMMDD_HHMMSS.srt`.
- `--workers N` paraleliza vídeos; relatório final em `subtitle_sync_report.txt` na raiz.
- Falha em uma legenda não toca no arquivo original (ffsubsync escreve em temp primeiro).

Limitações do ffsubsync (da doc oficial): corrige **offset global + framerate**; não conserta
cortes/removimentos *no meio* do conteúdo com um único deslocamento — para isso tente
`--split-penalty` (alinhamento piecewise experimental). Legenda de outro release/edit pode não
pontuar bem; nesse caso a única saída é baixar a versão correta.

---

## ✅ Receita final

> Gere sempre **`nome.pt.default.srt`** em **UTF-8**.

Isso faz o Jellyfin:

1. Reconhecer a legenda como portuguesa (`por`)
2. Marcar como padrão (`.default`)
3. Carregar automaticamente (com modo "Sempre mostrar")
4. Sem transcode (formato SRT de texto)

---

## 📝 Notas do ambiente Oracle

- Servidor: Jellyfin **12.4.0** em Docker (ARM), mídia via Google Drive montado com rclone.
- Usuários configurados com idioma `por`: demo, tvcasa (e demais ajustáveis pela UI).
- Configuração das bibliotecas de vídeo (Filmes/Séries/Animes): `AllowEmbeddedSubtitles=AllowText`
  - `SkipSubtitlesIfEmbeddedSubtitlesPresent=true`. Cursos ficou intencionalmente em
  `AllowAll` + `false`.
- Distribuição real dos sidecar `.srt` no acervo (175 arquivos, medido no servidor):
  `.pt.default` ×61 · `.en` ×54 · `.pt` ×21 · `.pt-BR` ×17 · `.pt.forced` ×4 · `.pt-BR.hi` ×3
  · demais casos pontuais (`.en.hi`, `.en.forced`, `.en.default`, numéricos de dedup).
- Validação empírica nos logs do servidor: um sidecar `*.pt.default.srt` aparece parseado como
  `Language=por`, `Codec=SUBRIP`, `IsExternal=true`, `IsDefault=true` — exatamente a receita
  deste guia. Nenhum stream PGS/VobSub aparece listado nas libs de vídeo (filtro `AllowText`
  ativo).
- Exemplo real funcionando: `Coyote vs. Acme (2026)...pt.default.srt` (IsDefault=true).

> Números de enum, trechos de código e histogramas verificados diretamente no servidor e no
> repositório `jellyfin/jellyfin` (branch release-12.z) em 2026-12-21.
