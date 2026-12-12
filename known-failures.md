# Falhas conhecidas da suíte na main

Testes que já falham por um motivo conhecido. A rotina os põe numa linha à parte e não os conta como regressão do dia.

(nenhuma registrada)

## Linha de base

Medida em 2026-12-12 na main `a5f81e8`, rodando `securo-test -n auto -q` e `npm test` no ambiente de nuvem:

- Backend: 14016 passaram, 3 pulados, 0 falhas, 8 avisos, 491 s (8 min 11 s).
- Frontend: 361 arquivos, 3491 testes, 0 falhas, 352 s (5 min 52 s); `npm ci` à parte.

Use para comparar: um total muito diferente, ou um tempo muito maior, merece uma linha no relatório.
