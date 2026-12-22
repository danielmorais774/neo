#!/bin/zsh
# Cards da política de comando no desktop (docs/terminal-e-busca-local-plan.md, F0).
#
# Lê o log do neo-desktop-tauri no Mac e conta as linhas `[policy]` (o veredito que
# vale) e `[policy-ts]` (o do parser novo, na sombra da F3a), com os motivos sem
# caminho nem número. Só contagens.
#
#   neo-core/scripts/medir_politica_desktop.sh              # tudo o que o log guarda
#   neo-core/scripts/medir_politica_desktop.sh 2026-12-08   # desde essa data
#   neo-core/scripts/medir_politica_desktop.sh 2026-12-08T12:00:00 # hora do log
set -u
setopt NULL_GLOB
LOGS="${MEDIR_LOGS_DESKTOP:-$HOME/Library/Logs/com.neo.desktop}"
DESDE="${1:-0000-00-00}"
arquivos=("$LOGS"/*.log)

linhas() {
  (( ${#arquivos} )) || return 0
  LC_ALL=C awk -v d="$DESDE" -v tag="[$1] " '
      /^\[[0-9]{4}-[0-9]{2}-[0-9]{2}\]/ {
        instante = substr($0, 2, 10) "T" substr($0, 14, 8)
        if (instante < d) next
        sub(/^\[[^]]+\]\[[^]]+\]\[[^]]+\]\[INFO\] /, "")
        if (index($0, tag "auto ") == 1 || index($0, tag "pede ") == 1) print
      }' "${arquivos[@]}"
}

for tag in policy policy-ts; do
  total=$(linhas "$tag" | wc -l | tr -d ' ')
  [ "$total" = 0 ] && { echo "== [$tag]: nada"; continue; }
  echo "== [$tag] desde $DESDE: $total"
  linhas "$tag" | LC_ALL=C sed -E 's/^\['"$tag"'\] (auto|pede)[^—]*— */\1 · /; s/ :: .*//' |
    LC_ALL=C sed -E 's#(/|~/)[^ ,;:)`]*#<caminho>#g; s/[0-9]+/N/g' | cut -c1-110 |
    sort | uniq -c | sort -rn | head -25
done

# A linha da sombra carrega os dois vereditos. A comparação usa só os comandos
# avaliados pelos dois parsers, mesmo se o log tiver rodado durante a janela.
linhas policy-ts | LC_ALL=C awk '
  /^\[policy-ts\] (auto|pede permissão) \(de=(auto|pede|pede-shell)\) — / { pares++ }
  /^\[policy-ts\] (auto|pede permissão) \(de=pede-shell\) — / { por_sintaxe++ }
  /^\[policy-ts\] auto \(de=pede-shell\) — / { evitados_sintaxe++ }
  /^\[policy-ts\] auto \(de=pede\) — / { evitados_outros++ }
  /^\[policy-ts\] pede permissão \(de=auto\) — / { novos++ }
  END {
    if (!pares) exit
    printf "== Comparação em sombra: %d comandos\n", pares
    printf "Cards por construção de shell que deixariam de pedir clique: %d de %d", evitados_sintaxe, por_sintaxe
    if (por_sintaxe) printf " (%.1f%%)", 100 * evitados_sintaxe / por_sintaxe
    printf "\nOutros cards que deixariam de pedir clique: %d\n", evitados_outros
    printf "Comandos hoje automáticos que passariam a pedir clique: %d\n", novos
  }'
