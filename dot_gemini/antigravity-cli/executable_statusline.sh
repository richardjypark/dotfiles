#!/usr/bin/env bash

input=$(cat)

ctx="" h5="" h5_amt="" h5_epoch="" h5_secs=""
d7="" d7_amt="" d7_epoch="" d7_secs=""
fb_label="" fb_pct="" fb_amt="" fb_epoch="" fb_secs=""
term_width=""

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
  def non_neg_int:
    if . == null or (type != "number") or (. < 0) then ""
    else floor
    end;
  def secs:
    if . == null or (type != "number") or (. <= 0) then ""
    else floor
    end;
  def iso_epoch:
    if type == "string" then
      (sub("(\\.[0-9]+)?(Z|\\+00:00)$"; "Z") | try fromdateiso8601 catch null)
      | if type == "number" and . > 86400 then floor else null end
    else null end;
  def reset_info:
    if type != "object" then {epoch: "", secs: ""}
    else
      (.reset_time | iso_epoch) as $ep
      | (.reset_in_seconds | secs) as $rs
      | if $ep != null then
          if $ep > now then
            (($ep - now) | floor) as $rem
            | {epoch: $ep, secs: (if $rem > 0 then $rem else 1 end)}
          else {epoch: "", secs: ""}
          end
        elif $rs != "" then
          {epoch: ((now + $rs) | floor), secs: $rs}
        else {epoch: "", secs: ""}
        end
    end;
  def pos_int:
    if . == null or (type != "number") or (. <= 0) or (. > 10000) then ""
    else floor
    end;
  def model_family:
    ascii_downcase
    | if contains("claude") or contains("opus") or contains("sonnet") or contains("haiku") then "claude"
      elif contains("gpt") or contains("openai") then "gpt"
      elif contains("gemini") or contains("neon") or contains("helium") or contains("carbon")
           or contains("hydrogen") or contains("argon") or contains("orchestrator") then "gemini"
      else "" end;
  def is_3p_key:
    ascii_downcase | test("(^|[-_])(3p|third[-_]?party)($|[-_])");
  def is_weekly:
    (.key | ascii_downcase | test("(^|[-_])(weekly|week|7d|7-?day|seven[-_]?day)($|[-_])"));
  def is_h5:
    (is_weekly | not)
    and ((.key | ascii_downcase | test("(^|[-_])(5h|5-?hour|five[-_]?hour)($|[-_])"))
         or ((.value | reset_info | .secs) | type == "number" and . > 0 and . <= 18000));

  obj as $root
  | ($root.model | obj) as $m
  | ($root.context_window | obj) as $cw
  | (($m.id | str | model_family) | if . == "" then ($m.display_name | str | model_family) else . end) as $family
  | [($root.quota | obj) | to_entries[]
      | select((.value | type) == "object" and .value.disabled != true
               and ((.value.remaining_fraction | type) == "number"
                    or (.value.remaining_amount | type) == "number"))] as $all_q
  | ([ $all_q[] | select($family != "" and (.key | ascii_downcase | contains($family))) ]) as $exact_q
  | ([ $all_q[] | select(($family == "claude" or $family == "gpt") and (.key | is_3p_key)) ]) as $third_q
  | (if ($exact_q | length) > 0 then $exact_q
     elif ($third_q | length) > 0 then $third_q
     else $all_q end) as $q
  | ($q | map(select(is_h5)) | first) as $q5
  | ($q | map(select(is_weekly and (.key != ($q5.key // "")))) | first) as $q7
  | (if $q5 == null and $q7 == null then ($q | first) else null end) as $qf
  | ($q5.value | reset_info) as $r5
  | ($q7.value | reset_info) as $r7
  | ($qf.value | reset_info) as $rf
  | @sh "ctx=\(if ($cw.remaining_percentage | type) == "number" then ($cw.remaining_percentage | clamp_pct)
               elif ($cw.used_percentage | type) == "number" then ((100 - $cw.used_percentage) | clamp_pct)
               else "" end)
         h5=\(($q5.value.remaining_fraction // null) | frac_pct)
         h5_amt=\(if ($q5.value.remaining_fraction | type) == "number" then "" else (($q5.value.remaining_amount // null) | non_neg_int) end)
         h5_epoch=\($r5.epoch)
         h5_secs=\($r5.secs)
         d7=\(($q7.value.remaining_fraction // null) | frac_pct)
         d7_amt=\(if ($q7.value.remaining_fraction | type) == "number" then "" else (($q7.value.remaining_amount // null) | non_neg_int) end)
         d7_epoch=\($r7.epoch)
         d7_secs=\($r7.secs)
         fb_label=\($qf.key | str)
         fb_pct=\(($qf.value.remaining_fraction // null) | frac_pct)
         fb_amt=\(if ($qf.value.remaining_fraction | type) == "number" then "" else (($qf.value.remaining_amount // null) | non_neg_int) end)
         fb_epoch=\($rf.epoch)
         fb_secs=\($rf.secs)
         term_width=\($root.terminal_width | pos_int)"
' <<<"$input" 2>/dev/null)"

rst=$'\033[0m' dim=$'\033[2m'
red=$'\033[31m' green=$'\033[32m' yellow=$'\033[33m' cyan=$'\033[36m'
bar=$'\xe2\x94\x82'
low_pct=20
week_secs=604800
day_secs=86400
underused_gap=15

pct_color() {
  if (($1 <= low_pct)); then
    printf '%s' "$red"
  elif (($1 <= 50)); then
    printf '%s' "$yellow"
  else
    printf '%s' "$green"
  fi
}

amt_color() {
  if (($1 <= 0)); then
    printf '%s' "$red"
  else
    printf '%s' "$green"
  fi
}

format_clock() {
  local epoch="$1" secs="$2" fmt="%H:%M"
  [[ -n $epoch && -n $secs ]] || return 0
  ((secs >= day_secs)) && fmt="%a %H:%M"
  date -d "@$epoch" "+$fmt" 2>/dev/null || date -r "$epoch" "+$fmt" 2>/dev/null
}

d7_spare=""
if [[ -n $d7 && -n $d7_secs ]] && ((d7 > low_pct && d7_secs > 0 && d7_secs <= week_secs - day_secs)); then
  time_left_pct=$(((d7_secs * 100) / week_secs))
  spare=$((d7 - time_left_pct))
  if ((spare >= underused_gap)); then
    d7_spare="$spare"
  fi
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

add_amt_metric() {
  local long="$1" short="$2" amt="$3" opt="$4" color
  color=$(amt_color "$amt")
  add_metric "${dim}${long}${rst} ${color}${amt} left${rst}" "${long} ${amt} left" \
    "${dim}${short}${rst} ${color}${amt}${rst}" "${short} ${amt}" bar "$opt"
}

add_underused_metric() {
  local long="$1" short="$2" pct="$3" opt="$4"
  add_metric "${dim}${long}${rst} ${cyan}${pct}%${rst}" \
    "${long} ${pct}%" \
    "${dim}${short}${rst} ${cyan}${pct}%${rst}" \
    "${short} ${pct}%" bar "$opt"
}

add_reset_metric() {
  local epoch="$1" secs="$2" opt="$3" clock
  clock=$(format_clock "$epoch" "$secs")
  [[ -n $clock ]] || return 0
  add_metric "${dim}${clock}${rst}" "${clock}" "${dim}@${clock}${rst}" "@${clock}" space "$opt"
}

[[ -n $ctx ]] && add_pct_metric context ctx "$ctx" 0

if [[ -n $h5 || -n $h5_amt ]]; then
  if [[ -n $h5 ]]; then
    add_pct_metric "5-hour limit" 5h "$h5" 0
  else
    add_amt_metric "5-hour limit" 5h "$h5_amt" 0
  fi
  add_reset_metric "$h5_epoch" "$h5_secs" 0
  if [[ -n $d7 ]] && ((d7 <= low_pct)); then
    add_pct_metric "7-day limit" 7d "$d7" 0
    add_reset_metric "$d7_epoch" "$d7_secs" 2
  elif [[ -n $d7_spare ]]; then
    add_underused_metric "7-day limit" 7d "$d7" 1
    add_reset_metric "$d7_epoch" "$d7_secs" 1
  elif [[ -n $d7_amt ]] && ((d7_amt <= 0)); then
    add_amt_metric "7-day limit" 7d "$d7_amt" 0
    add_reset_metric "$d7_epoch" "$d7_secs" 2
  fi
elif [[ -n $d7 || -n $d7_amt ]]; then
  if [[ -n $d7_spare ]]; then
    add_underused_metric "weekly limit" 7d "$d7" 0
  elif [[ -n $d7 ]]; then
    add_pct_metric "weekly limit" 7d "$d7" 0
  else
    add_amt_metric "weekly limit" 7d "$d7_amt" 0
  fi
  add_reset_metric "$d7_epoch" "$d7_secs" 0
elif [[ -n $fb_pct || -n $fb_amt ]]; then
  label="${fb_label:-quota}"
  if [[ -n $fb_pct ]]; then
    add_pct_metric "$label" "$label" "$fb_pct" 0
  else
    add_amt_metric "$label" "$label" "$fb_amt" 0
  fi
  add_reset_metric "$fb_epoch" "$fb_secs" 0
fi

((${#met_full_col[@]} > 0)) || exit 0

build_line() {
  local mode="$1" i
  out="" plain=""
  for ((i = 0; i < ${#met_full_col[@]}; i++)); do
    [[ $mode == compact && ${met_opt[i]} -ge 2 ]] && continue
    [[ $mode == minimal && ${met_opt[i]} -ge 1 ]] && continue
    if [[ -n $plain ]]; then
      if [[ ${met_join[i]} == bar ]]; then
        out+=" ${dim}${bar}${rst} "
        plain+=" | "
      else
        out+=" "
        plain+=" "
      fi
    fi
    if [[ $mode == full ]]; then
      out+="${met_full_col[i]}"
      plain+="${met_full_txt[i]}"
    else
      out+="${met_short_col[i]}"
      plain+="${met_short_txt[i]}"
    fi
  done
}

right_margin=2
if [[ -n $term_width ]]; then
  avail=$((term_width - right_margin))
  for mode in full short compact minimal; do
    build_line "$mode"
    if ((avail > 0 && ${#plain} <= avail)); then
      pad=$((avail - ${#plain}))
      if ((pad > 0)); then
        printf '%*s%s' "$pad" "" "$out"
      else
        printf '%s' "$out"
      fi
      exit 0
    fi
  done
  printf '%s' "$out"
  exit 0
fi

build_line full
printf '%s' "$out"
