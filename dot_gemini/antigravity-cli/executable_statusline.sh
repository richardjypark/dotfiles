#!/usr/bin/env bash

input=$(cat)

ctx="" h5="" h5_reset="" d7="" d7_reset="" fallback_label="" fallback_pct="" fallback_reset="" term_width=""

eval "$(jq -r '
  def obj:
    if type == "object" then . else {} end;
  def str:
    if type == "string" then . else "" end;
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
  def pos_int:
    if . == null or (type != "number") or (. <= 0) or (. > 10000) then ""
    else floor
    end;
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
  | ($root.context_window | obj) as $cw
  | (($m.id | str | model_family) | if . == "" then ($m.display_name | str | model_family) else . end) as $family
  | [($root.quota | obj) | to_entries[]
      | select((.value | type) == "object" and .value.disabled != true and (.value.remaining_fraction | type) == "number")] as $all_q
  | ([ $all_q[] | select($family != "" and (.key | ascii_downcase | contains($family))) ]) as $fam_q
  | (if ($fam_q | length) > 0 then $fam_q else $all_q end) as $q
  | ($q | map(select(is_h5)) | first) as $q5
  | ($q | map(select(is_weekly and (.key != ($q5.key // "")))) | first) as $q7
  | (if $q5 == null and $q7 == null then ($q | first) else null end) as $qf
  | @sh "ctx=\(if ($cw.remaining_percentage | type) == "number" then ($cw.remaining_percentage | clamp_pct)
               elif ($cw.used_percentage | type) == "number" then ((100 - $cw.used_percentage) | clamp_pct)
               else "" end)
         h5=\(($q5.value.remaining_fraction // null) | frac_pct)
         h5_reset=\(($q5.value.reset_in_seconds // null) | secs)
         d7=\(($q7.value.remaining_fraction // null) | frac_pct)
         d7_reset=\(($q7.value.reset_in_seconds // null) | secs)
         fallback_label=\($qf.key | str)
         fallback_pct=\(($qf.value.remaining_fraction // null) | frac_pct)
         fallback_reset=\(($qf.value.reset_in_seconds // null) | secs)
         term_width=\($root.terminal_width | pos_int)"
' <<<"$input" 2>/dev/null)"

rst=$'\033[0m' dim=$'\033[2m'
red=$'\033[31m' green=$'\033[32m' yellow=$'\033[33m'
bar=$'\xe2\x94\x82'
sep=" ${dim}${bar}${rst} "

pct_color() {
  if (($1 <= 20)); then
    printf '%s' "$red"
  elif (($1 <= 50)); then
    printf '%s' "$yellow"
  else
    printf '%s' "$green"
  fi
}

out=""
plain=""

append_segment() {
  if [[ -n $out ]]; then
    out+="$sep"
    plain+=" | "
  fi
  out+="$1"
  plain+="$2"
}

append_reset() {
  local secs="$1" target fmt="%H:%M" reset
  [[ -n $secs ]] || return 0
  ((secs >= 86400)) && fmt="%a %H:%M"
  target=$(($(date +%s) + secs))
  reset=$(date -d "@$target" "+$fmt" 2>/dev/null || date -r "$target" "+$fmt" 2>/dev/null)
  if [[ -n $reset ]]; then
    out+=" ${dim}resets ${reset}${rst}"
    plain+=" resets ${reset}"
  fi
}

if [[ -n $ctx ]]; then
  append_segment "${dim}context${rst} $(pct_color "$ctx")${ctx}% left${rst}" "context ${ctx}% left"
fi

if [[ -n $h5 ]]; then
  append_segment "${dim}5-hour limit${rst} $(pct_color "$h5")${h5}% left${rst}" "5-hour limit ${h5}% left"
  if ((h5 <= 20)); then
    append_reset "$h5_reset"
  fi
  if [[ -n $d7 ]] && ((d7 <= 20)); then
    append_segment "${dim}7-day limit${rst} ${red}${d7}% left${rst}" "7-day limit ${d7}% left"
  fi
elif [[ -n $d7 ]]; then
  append_segment "${dim}weekly limit${rst} $(pct_color "$d7")${d7}% left${rst}" "weekly limit ${d7}% left"
  if ((d7 <= 20)); then
    append_reset "$d7_reset"
  fi
elif [[ -n $fallback_pct ]]; then
  label="${fallback_label:-quota}"
  append_segment "${dim}${label}${rst} $(pct_color "$fallback_pct")${fallback_pct}% left${rst}" "${label} ${fallback_pct}% left"
  if ((fallback_pct <= 20)); then
    append_reset "$fallback_reset"
  fi
fi

[[ -n $out ]] || exit 0

right_margin=2
if [[ -n $term_width ]]; then
  pad=$((term_width - right_margin - ${#plain}))
  if ((pad > 0)); then
    printf '%*s%s' "$pad" "" "$out"
    exit 0
  fi
fi

printf '%s' "$out"
