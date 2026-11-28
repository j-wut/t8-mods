#!/bin/sh
# Builds mod/ReplayDrill/dlls/main.dll with clang + lld (no Visual Studio needed).
set -e
cd "$(dirname "$0")"
OUT=../../mod/ReplayDrill/dlls
mkdir -p build "$OUT"
llvm-dlltool -m i386:x86-64 -d kernel32.def -l build/kernel32.lib
llvm-dlltool -m i386:x86-64 -d winmm.def -l build/winmm.lib
llvm-dlltool -m i386:x86-64 -d UE4SS.def -l build/UE4SS.lib
clang --target=x86_64-pc-windows-msvc -std=c++20 -O2 -Wall -fno-exceptions -fno-rtti \
  -fno-builtin -ffreestanding -nostdlib -nostdinc++ -mno-stack-arg-probe \
  -c main.cpp -o build/main.obj
lld-link /dll /nodefaultlib /entry:_DllMainCRTStartup /machine:x64 /out:"$OUT/main.dll" /implib:build/main.lib \
  build/main.obj build/kernel32.lib build/winmm.lib build/UE4SS.lib
echo "built $OUT/main.dll"
