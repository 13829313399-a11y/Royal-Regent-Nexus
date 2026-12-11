#!/bin/sh
set -eu
cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
case "$(git branch --show-current)" in
  feature/iqc|feature/iqc-*) ;;
  *) echo "请在独立 IQC 功能分支执行。" >&2; exit 1 ;;
esac
for state in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD rebase-apply rebase-merge; do
  if test -e "$(git rev-parse --git-path "$state")"; then
    echo "已有 Git 操作未完成：$state" >&2; exit 1
  fi
done
if test -n "$(git status --porcelain --untracked-files=all)"; then
  echo "工作区不干净。请先核实并保存修改，再同步。" >&2; exit 1
fi
branch=$(git branch --show-current)
git fetch origin main
main=$(git rev-parse FETCH_HEAD)
remote=$(git ls-remote --heads origin "refs/heads/$branch")
if test -n "$remote"; then
  git fetch origin "$branch"
  git merge --no-edit FETCH_HEAD
fi
git merge --no-edit "$main"
