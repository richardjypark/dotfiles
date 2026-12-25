#!/usr/bin/env bash

input=$(cat)

model="" effort="" fast="false" cwd="" proj="" wt="" ctx="" h5="" h5_reset="" d7="" d7_reset="" cold=""
eval "$(jq -r '
  def obj:
    if type == "object" then . else {} end;
  def str:
    if type == "string" then . else "" end;
  def clamp_pct:
    floor | if . < 0 then 0 elif . > 100 then 100 else . end;
  def left:
    if type == "number" then ((100 - .) | clamp_pct) else "" end;
  def epoch:
    if type == "number" and . > 0 then floor else "" end;
  def first_str($a; $b):
    ($a | str) as $x | if $x != "" then $x else ($b | str) end;

  obj as $root
  | ($root.workspace | obj) as $ws
  | ($root.context_window | obj) as $cw
  | ($root.rate_limits | obj) as $rl
  | ($rl.five_hour | obj) as $r5
  | ($rl.seven_day | obj) as $r7
  | ($root.prompt_cache | obj) as $pc
  | @sh "model=\($root.model | obj | .display_name | str)
         effort=\($root.effort | obj | .level | str)
         fast=\(if $root.fast_mode == true then "true" else "false" end)
         cwd=\(first_str($ws.current_dir; $root.cwd))
         proj=\($ws.project_dir | str)
         wt=\(first_str($root.worktree | obj | .name; $ws.git_worktree))
         ctx=\(if ($cw.remaining_percentage | type) == "number" then ($cw.remaining_percentage | clamp_pct)
               else ($cw.used_percentage | left) end)
         h5=\($r5.used_percentage | left)
         h5_reset=\($r5.resets_at | epoch)
         d7=\($r7.used_percentage | left)
         d7_reset=\($r7.resets_at | epoch)
         cold=\(if $pc.caching_observed == true
                  and ($pc.warm == false or (($pc.expires_at | type) == "number" and $pc.expires_at <= now))
                  and ($pc.recache_tokens_if_cold | type) == "number" and $pc.recache_tokens_if_cold >= 1000
                then ($pc.recache_tokens_if_cold / 1000 | floor) else "" end)"
' <<<"$input" 2>/dev/null)"

rst=$'\033[0m' dim=$'\033[2m' bold=$'\033[1m'
red=$'\033[31m' green=$'\033[32m' yellow=$'\033[33m'
blue=$'\033[34m' magenta=$'\033[35m' cyan=$'\033[36m'
branch_glyph=$'\xee\x82\xa0'
bar=$'\xe2\x94\x82'
low_pct=20
week_secs=604800
day_secs=86400
underused_gap=15
now=$(date +%s)

pct_color() {
  if (($1 <= low_pct)); then
    printf '%s' "$red"
  elif (($1 <= 50)); then
    printf '%s' "$yellow"
  else
    printf '%s' "$green"
  fi
}

reset_clock() {
  local epoch="$1" fmt="%H:%M"
  [[ -n $epoch ]] && ((epoch > now)) || return 0
  ((now + day_secs <= epoch)) && fmt="%a %H:%M"
  date -d "@$epoch" "+$fmt" 2>/dev/null || date -r "$epoch" "+$fmt" 2>/dev/null
}

d7_spare=""
if [[ -n $d7 && -n $d7_reset ]] && ((d7 > low_pct && d7_reset > now)); then
  d7_secs=$((d7_reset - now))
  if ((d7_secs <= week_secs - day_secs)); then
    time_left_pct=$(((d7_secs * 100) / week_secs))
    spare=$((d7 - time_left_pct))
    if ((spare >= underused_gap)); then
      d7_spare="$spare"
    fi
  fi
fi

id_col=() id_txt=() id_join=() id_rank=()
add_id() {
  id_col+=("$1")
  id_txt+=("$2")
  id_join+=("$3")
  id_rank+=("$4")
}

host="${HOSTNAME:-$(hostname 2>/dev/null)}"
[[ -n $host ]] && add_id "${dim}${host}${rst}" "$host" "" 1

[[ -z $proj ]] && proj=$cwd
[[ -n $proj ]] && add_id "${bold}${blue}${proj##*/}${rst}" "${proj##*/}" " " 0
if [[ -n $cwd && -n $proj && $cwd != "$proj" ]]; then
  if [[ $cwd == "$proj"/* ]]; then
    add_id "${blue}/${cwd#"$proj"/}${rst}" "/${cwd#"$proj"/}" "" 3
  else
    add_id "${dim}→${rst}${blue}${cwd##*/}${rst}" ">${cwd##*/}" "" 3
  fi
fi

if [[ -n $cwd ]] && git -C "$cwd" --no-optional-locks rev-parse --git-dir >/dev/null 2>&1; then
  branch=$(git -C "$cwd" --no-optional-locks symbolic-ref --short -q HEAD 2>/dev/null)
  if [[ -z $branch ]] && command -v jj >/dev/null 2>&1; then
    branch=$(cd "$cwd" && jj log --ignore-working-copy --no-graph \
      -r 'heads(::@ & bookmarks())' \
      -T 'local_bookmarks.map(|b| b.name()).join(",") ++ "\n"' 2>/dev/null | paste -sd, -)
    if [[ -z $branch ]]; then
      branch=$(cd "$cwd" && jj log --ignore-working-copy --no-graph -r @ \
        -T '"@" ++ change_id.shortest(4)' 2>/dev/null)
    fi
  fi
  if [[ -z $branch ]]; then
    branch="@$(git -C "$cwd" --no-optional-locks rev-parse --short HEAD 2>/dev/null)"
  fi
  if ! git -C "$cwd" --no-optional-locks diff --quiet 2>/dev/null ||
    ! git -C "$cwd" --no-optional-locks diff --cached --quiet 2>/dev/null; then
    add_id "${yellow}${branch_glyph} ${branch}*${rst}" "B ${branch}*" " " 7
  else
    add_id "${green}${branch_glyph} ${branch}${rst}" "B ${branch}" " " 7
  fi
fi

[[ -n $wt ]] && add_id "${magenta}wt:${wt}${rst}" "wt:${wt}" " " 4
[[ -n ${VIRTUAL_ENV:-} ]] && add_id "${dim}venv:${VIRTUAL_ENV##*/}${rst}" "venv:${VIRTUAL_ENV##*/}" " " 2

if [[ -n $model ]]; then
  if [[ $fast == "true" ]]; then
    add_id "${cyan}${model}${rst}${yellow}⚡${rst}" "${model}xx" " " 6
  else
    add_id "${cyan}${model}${rst}" "$model" " " 6
  fi
  [[ -n $effort ]] && add_id "${dim}·${rst}${effort}" ".${effort}" "" 5
fi

met_full_col=() met_full_txt=() met_short_col=() met_short_txt=() met_join=() met_opt=()
add_metric() {
  met_full_col+=("$1")
  met_full_txt+=("$2")
  met_short_col+=("$3")
  met_short_txt+=("$4")
  met_join+=("$5")
  met_opt+=("$6")
}

add_pct_metric() {
  local long="$1" short="$2" pct="$3" opt="$4" color
  color=$(pct_color "$pct")
  add_metric "${dim}${long}${rst} ${color}${pct}% left${rst}" "${long} ${pct}% left" \
    "${dim}${short}${rst} ${color}${pct}%${rst}" "${short} ${pct}%" bar "$opt"
}

add_underused_metric() {
  local long="$1" short="$2" pct="$3" opt="$4"
  add_metric "${dim}${long}${rst} ${cyan}${pct}%${rst}" \
    "${long} ${pct}%" \
    "${dim}${short}${rst} ${cyan}${pct}%${rst}" \
    "${short} ${pct}%" bar "$opt"
}

add_reset_metric() {
  local epoch="$1" opt="$2" clock
  clock=$(reset_clock "$epoch")
  [[ -n $clock ]] || return 0
  add_metric "${dim}${clock}${rst}" "${clock}" "${dim}@${clock}${rst}" "@${clock}" space "$opt"
}

[[ -n $ctx ]] && add_pct_metric context ctx "$ctx" 0

if [[ -n $cold ]]; then
  add_metric "${yellow}cache cold ${cold}k${rst}" "cache cold ${cold}k" \
    "${yellow}cold ${cold}k${rst}" "cold ${cold}k" bar 1
fi

if [[ -n $h5 ]]; then
  add_pct_metric "5-hour limit" 5h "$h5" 0
  add_reset_metric "$h5_reset" 0
  if [[ -n $d7 ]] && ((d7 <= low_pct)); then
    add_pct_metric "7-day limit" 7d "$d7" 0
    add_reset_metric "$d7_reset" 2
  elif [[ -n $d7_spare ]]; then
    add_underused_metric "7-day limit" 7d "$d7" 1
    add_reset_metric "$d7_reset" 1
  fi
elif [[ -n $d7 ]]; then
  if [[ -n $d7_spare ]]; then
    add_underused_metric "7-day limit" 7d "$d7" 0
  else
    add_pct_metric "7-day limit" 7d "$d7" 0
  fi
  add_reset_metric "$d7_reset" 0
fi

identity_line() {
  local level="$1" i
  line_col="" line_txt=""
  for ((i = 0; i < ${#id_col[@]}; i++)); do
    ((id_rank[i] != 0 && id_rank[i] <= level)) && continue
    if [[ -n $line_txt ]]; then
      line_col+="${id_join[i]}"
      line_txt+="${id_join[i]}"
    fi
    line_col+="${id_col[i]}"
    line_txt+="${id_txt[i]}"
  done
}

metrics_line() {
  local mode="$1" i
  metric_col="" metric_txt=""
  for ((i = 0; i < ${#met_full_col[@]}; i++)); do
    [[ $mode == compact && ${met_opt[i]} -ge 2 ]] && continue
    [[ $mode == minimal && ${met_opt[i]} -ge 1 ]] && continue
    if [[ -n $metric_txt ]]; then
      if [[ ${met_join[i]} == bar ]]; then
        metric_col+=" ${dim}${bar}${rst} "
        metric_txt+=" | "
      else
        metric_col+=" "
        metric_txt+=" "
      fi
    fi
    if [[ $mode != full ]]; then
      metric_col+="${met_short_col[i]}"
      metric_txt+="${met_short_txt[i]}"
    else
      metric_col+="${met_full_col[i]}"
      metric_txt+="${met_full_txt[i]}"
    fi
  done
}

avail=""
if [[ ${COLUMNS:-} =~ ^[1-9][0-9]{0,4}$ ]] && ((COLUMNS > 4)); then
  avail=$((COLUMNS - 4))
fi

fits() {
  [[ -z $avail ]] || ((${#1} <= avail))
}

single_line() {
  identity_line "$1"
  metrics_line "$2"
  single_col="$line_col" single_txt="$line_txt"
  if [[ -n $line_txt && -n $metric_txt ]]; then
    single_col+=" ${dim}${bar}${rst} "
    single_txt+=" | "
  fi
  single_col+="$metric_col"
  single_txt+="$metric_txt"
}

for step in "0 full" "1 full" "2 full" "3 full" "3 short" "4 short" "5 short"; do
  read -r level mode <<<"$step"
  single_line "$level" "$mode"
  if fits "$single_txt"; then
    [[ -n $single_txt ]] && printf '%s' "$single_col"
    exit 0
  fi
done

for level in 0 1 2 3 4 5 6 7; do
  identity_line "$level"
  fits "$line_txt" && break
done
top="$line_col"

metrics_line full
fits "$metric_txt" || metrics_line short
fits "$metric_txt" || metrics_line compact
fits "$metric_txt" || metrics_line minimal

if [[ -n $line_txt && -n $metric_txt ]]; then
  printf '%s\n%s' "$top" "$metric_col"
else
  printf '%s%s' "$top" "$metric_col"
fi
