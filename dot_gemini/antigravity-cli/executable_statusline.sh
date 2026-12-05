#!/usr/bin/env bash

input=$(cat)

model="" effort="" cwd="" proj="" vcs_branch="" vcs_dirty="false" ctx=""
h5="" h5_reset="" d7="" d7_reset="" fallback_label="" fallback_pct="" fallback_reset=""

eval "$(jq -r '
  def obj:
    if type == "object" then . else {} end;
  def str:
    if type == "string" then . else "" end;
  def non_empty_str:
    if type == "string" and length > 0 then . else null end;
  def clamp_pct:
    if . == null or (type != "number") then ""
    else (floor | if . < 0 then 0 elif . > 100 then 100 else . end)
    end;
  def frac_pct:
    if . == null or (type != "number") then ""
    else ((. * 100) | clamp_pct)
    end;
  def secs:
    if . == null or (type != "number") or (. <= 0) then ""
    else floor
    end;
  def strip_effort($e):
    (" (" + ($e | ascii_downcase) + ")") as $suffix
    | if ($e | length) > 0 and (ascii_downcase | endswith($suffix)) then
        .[0:(length - ($suffix | length))]
      else . end;
  def model_family:
    ascii_downcase
    | if contains("claude") or contains("opus") or contains("sonnet") or contains("haiku") then "claude"
      elif contains("gemini") then "gemini"
      elif contains("gpt") or contains("openai") then "gpt"
      else "" end;
  def is_weekly:
    (.key | ascii_downcase | test("(^|[-_])(weekly|week|7d|7-?day|seven[-_]?day)($|[-_])"));
  def is_h5:
    (is_weekly | not)
    and ((.key | ascii_downcase | test("(^|[-_])(5h|5-?hour|five[-_]?hour)($|[-_])"))
         or ((.value.reset_in_seconds | type) == "number" and .value.reset_in_seconds > 0 and .value.reset_in_seconds <= 18000));

  obj as $root
  | ($root.model | obj) as $m
  | ($root.workspace | obj) as $ws
  | ($root.vcs | obj) as $vcs
  | ($root.context_window | obj) as $cw
  | ($m.effort | str) as $effort
  | ((($m.display_name | non_empty_str) // ($m.id | str)) | strip_effort($effort)) as $model
  | ((($m.id | non_empty_str) // ($m.display_name | str)) | model_family) as $family
  | [($root.quota | obj) | to_entries[]
      | select((.value | type) == "object" and .value.disabled != true and (.value.remaining_fraction | type) == "number")] as $all_q
  | ([ $all_q[] | select($family != "" and (.key | ascii_downcase | contains($family))) ]) as $fam_q
  | (if ($fam_q | length) > 0 then $fam_q else $all_q end) as $q
  | ($q | map(select(is_h5)) | first) as $q5
  | ($q | map(select(is_weekly and (.key != ($q5.key // "")))) | first) as $q7
  | (if $q5 == null and $q7 == null then ($q | first) else null end) as $qf
  | @sh "model=\($model)
         effort=\($effort)
         cwd=\(($ws.current_dir | non_empty_str) // ($root.cwd | str))
         proj=\($ws.project_dir | str)
         vcs_branch=\($vcs.branch | str)
         vcs_dirty=\($vcs.dirty == true)
         ctx=\(if ($cw.remaining_percentage | type) == "number" then ($cw.remaining_percentage | clamp_pct)
               elif ($cw.used_percentage | type) == "number" then ((100 - $cw.used_percentage) | clamp_pct)
               else "" end)
         h5=\(($q5.value.remaining_fraction // null) | frac_pct)
         h5_reset=\(($q5.value.reset_in_seconds // null) | secs)
         d7=\(($q7.value.remaining_fraction // null) | frac_pct)
         d7_reset=\(($q7.value.reset_in_seconds // null) | secs)
         fallback_label=\($qf.key | str)
         fallback_pct=\(($qf.value.remaining_fraction // null) | frac_pct)
         fallback_reset=\(($qf.value.reset_in_seconds // null) | secs)"
' <<<"$input" 2>/dev/null)"

rst=$'\033[0m' dim=$'\033[2m' bold=$'\033[1m'
red=$'\033[31m' green=$'\033[32m' yellow=$'\033[33m'
blue=$'\033[34m' cyan=$'\033[36m'
branch_glyph=$'\xee\x82\xa0'

pct_color() {
  if (($1 <= 20)); then
    printf '%s' "$red"
  elif (($1 <= 50)); then
    printf '%s' "$yellow"
  else
    printf '%s' "$green"
  fi
}

format_reset() {
  local secs="$1" target fmt="%H:%M" reset
  [[ -n $secs ]] || return 0
  ((secs >= 86400)) && fmt="%a %H:%M"
  target=$(($(date +%s) + secs))
  reset=$(date -d "@$target" "+$fmt" 2>/dev/null || date -r "$target" "+$fmt" 2>/dev/null)
  [[ -n $reset ]] && printf ' %sresets %s%s' "$dim" "$reset" "$rst"
}

out="${dim}${HOSTNAME:-$(hostname)}${rst}"

[[ -z $proj ]] && proj=$cwd
if [[ -n $proj ]]; then
  proj_name=${proj##*/}
  [[ -z $proj_name ]] && proj_name=$proj
  out+=" ${bold}${blue}${proj_name}${rst}"
fi
if [[ -n $cwd && $cwd != "$proj" ]]; then
  if [[ $cwd == "$proj"/* ]]; then
    out+="${blue}/${cwd#"$proj"/}${rst}"
  else
    out+="${dim}→${rst}${blue}${cwd##*/}${rst}"
  fi
fi

branch=""
dirty="false"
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
  if [[ -z $branch && -n $vcs_branch && $vcs_branch != "HEAD" ]]; then
    branch=$vcs_branch
  fi
  if [[ -z $branch ]]; then
    sha=$(git -C "$cwd" --no-optional-locks rev-parse --short HEAD 2>/dev/null)
    [[ -n $sha ]] && branch="@${sha}"
  fi
  if ! git -C "$cwd" --no-optional-locks diff --quiet 2>/dev/null ||
    ! git -C "$cwd" --no-optional-locks diff --cached --quiet 2>/dev/null ||
    [[ $vcs_dirty == "true" ]]; then
    dirty="true"
  fi
elif [[ -n $vcs_branch ]]; then
  branch=$vcs_branch
  [[ $vcs_dirty == "true" ]] && dirty="true"
fi
if [[ -n $branch ]]; then
  if [[ $dirty == "true" ]]; then
    out+=" ${yellow}${branch_glyph} ${branch}*${rst}"
  else
    out+=" ${green}${branch_glyph} ${branch}${rst}"
  fi
fi

[[ -n ${VIRTUAL_ENV:-} ]] && out+=" ${dim}venv:${VIRTUAL_ENV##*/}${rst}"

if [[ -n $model ]]; then
  out+=" ${cyan}${model}${rst}"
  [[ -n $effort ]] && out+="${dim}·${rst}${effort}"
fi

sep=" ${dim}│${rst} "
[[ -n $ctx ]] && out+="${sep}${dim}context${rst} $(pct_color "$ctx")${ctx}% left${rst}"

if [[ -n $h5 ]]; then
  out+="${sep}${dim}5-hour limit${rst} $(pct_color "$h5")${h5}% left${rst}"
  if ((h5 <= 20)); then
    out+=$(format_reset "$h5_reset")
  fi
  [[ -n $d7 ]] && ((d7 <= 20)) && out+="${sep}${dim}7-day limit${rst} ${red}${d7}% left${rst}"
elif [[ -n $d7 ]]; then
  out+="${sep}${dim}weekly limit${rst} $(pct_color "$d7")${d7}% left${rst}"
  if ((d7 <= 20)); then
    out+=$(format_reset "$d7_reset")
  fi
elif [[ -n $fallback_pct ]]; then
  out+="${sep}${dim}${fallback_label}${rst} $(pct_color "$fallback_pct")${fallback_pct}% left${rst}"
  if ((fallback_pct <= 20)); then
    out+=$(format_reset "$fallback_reset")
  fi
fi

printf '%s' "$out"
