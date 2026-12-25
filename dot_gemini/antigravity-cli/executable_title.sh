#!/usr/bin/env bash

input=$(cat)

state="" pending="false" title="" proj=""

eval "$(jq -r '
  def obj:
    if type == "object" then . else {} end;
  def arr:
    if type == "array" then . else [] end;
  def str:
    if type == "string" then . else "" end;
  def clean:
    str | gsub("[\\x00-\\x1f\\x7f]"; " ") | gsub("\\s+"; " ") | sub("^ "; "") | sub(" $"; "");
  def clip($n):
    if length > $n then (.[0:($n - 3)] | sub(" +$"; "")) + "..." else . end;
  def base:
    clean | sub("/+$"; "") | split("/") | last // "";
  def first_non_empty($a; $b; $c):
    if $a != "" then $a elif $b != "" then $b else $c end;

  obj as $root
  | ($root.workspace | obj) as $ws
  | ($root.tool_confirmation_pending == true
     or ([($root.subagents | arr)[] | select(type == "object" and .status == "waiting")] | length > 0)) as $pend
  | first_non_empty(($ws.project_dir | base); ($ws.current_dir | base); ($root.cwd | base)) as $proj
  | ($root.conversation_title | clean | clip(40)) as $title
  | @sh "state=\($root.agent_state | clean)
         pending=\(if $pend then "true" else "false" end)
         title=\($title)
         proj=\($proj)"
' <<<"$input" 2>/dev/null)"

if [[ -z $proj && -z $title && $pending != "true" ]]; then
  exit 0
fi

if [[ $pending == "true" ]]; then
  prefix="[!]"
else
  case "$state" in
    thinking|working|tool_use|initializing) prefix="[~]" ;;
    *) prefix="agy" ;;
  esac
fi

dot=$'\xc2\xb7'
body="$proj"
if [[ -n $title ]]; then
  if [[ -n $body ]]; then
    body+=" ${dot} ${title}"
  else
    body="$title"
  fi
fi

if [[ -n $body ]]; then
  printf '%s %s\n' "$prefix" "$body"
else
  printf '%s\n' "$prefix"
fi
