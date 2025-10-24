# analizador.py
# ---------------------------------------------------------------------------------------
# Analizador LL(1) con Flask + Graphviz (nombres de gramática en ESPAÑOL)
# - Errores visibles en HTML (Tipo/Fase, Línea, Columna) y guardados con mensaje en errores.txt
# - Guarda en la MISMA carpeta: errores.txt, tabla_transicion.txt,
#   arbol(.dot/.png) y arbol_compacto(.dot/.png)
# - Inyección de PATH para Graphviz en Windows si 'dot' no está en PATH
# - Diagnóstico de Graphviz en graphviz_error.txt
# ---------------------------------------------------------------------------------------

from __future__ import annotations
from flask import Flask, request, render_template_string, send_file
from dataclasses import dataclass
from typing import List, Dict, Tuple, Set
import os, shutil, traceback

# ========= Asegurar Graphviz 'dot' disponible (Windows helper) =======================
if os.name == "nt" and not shutil.which("dot"):
    possible = r"C:\Program Files\Graphviz\bin"
    if os.path.isdir(possible):
        os.environ["PATH"] = possible + os.pathsep + os.environ.get("PATH", "")

# ========= Importar graphviz de Python ===============================================
try:
    from graphviz import Digraph
    GRAPHVIZ_OK = True
except Exception:
    GRAPHVIZ_OK = False

# ============================== LÉXICO ===============================================
class T:
    CLASS="class"; INT="int"; VOID="void"; RETURN="return"
    ID="id"; NUMBER="number"
    PLUS="+"; MINUS="-"; STAR="*"; SLASH="/"
    LT="<"; GT=">"; EQEQ="=="; ASSIGN="="
    COMMA=","; SEMI=";"; LPAREN="("; RPAREN=")"; LBRACE="{"; RBRACE="}"
    EOF="$"; ERROR="?"

KEYWORDS = {"class":T.CLASS, "int":T.INT, "void":T.VOID, "return":T.RETURN}

@dataclass
class Token:
    type: str
    lexeme: str
    line: int
    col: int
    msg: str|None = None

class Lexer:
    def __init__(self, src: str):
        self.src = src or ""
        self.i = 0
        self.line = 1
        self.col = 1
        self.errors: List[dict] = []   # [{phase,line,col,msg}]

    def _peek(self, k=0) -> str:
        j = self.i + k
        if 0 <= j < len(self.src): return self.src[j]
        return "\0"

    def _next(self) -> str:
        if self.i >= len(self.src): return "\0"
        c = self.src[self.i]; self.i += 1
        if c == "\n": self.line += 1; self.col = 1
        else: self.col += 1
        return c

    def _err(self, msg: str):
        self.errors.append({"phase":"Léxico","line":self.line,"col":self.col,"msg":msg})

    def _skip_ws_comments(self):
        again = True
        while again:
            again = False
            while self._peek().isspace(): self._next()
            # // comentario línea
            if self._peek()=="/" and self._peek(1)=="//"[1]:
                while self._peek() not in ("\n","\0"): self._next()
                again = True
            # /* ... */ comentario bloque
            elif self._peek()=="/" and self._peek(1)=="*":
                self._next(); self._next()
                while not (self._peek()=="*" and self._peek(1)=="/") and self._peek()!="\0":
                    self._next()
                if self._peek()=="\0":
                    self._err("Comentario sin cerrar /* */")
                    break
                self._next(); self._next()
                again = True

    def next_token(self) -> Token:
        self._skip_ws_comments()
        l, c = self.line, self.col
        ch = self._peek()
        if ch == "\0": return Token(T.EOF, "", l, c)

        if ch.isalpha() or ch=="_":
            sb=[]
            while self._peek().isalnum() or self._peek()=="_":
                sb.append(self._next())
            lex = "".join(sb)
            t = KEYWORDS.get(lex, T.ID)
            return Token(t, lex, l, c)

        if ch.isdigit():
            sb=[]
            while self._peek().isdigit():
                sb.append(self._next())
            return Token(T.NUMBER, "".join(sb), l, c)

        if ch == "=":
            self._next()
            if self._peek()=="=":
                self._next(); return Token(T.EQEQ, "==", l, c)
            return Token(T.ASSIGN, "=", l, c)

        table = {
            "+":T.PLUS, "-":T.MINUS, "*":T.STAR, "/":T.SLASH,
            "<":T.LT, ">":T.GT, ",":T.COMMA, ";":T.SEMI,
            "(":T.LPAREN, ")":T.RPAREN, "{":T.LBRACE, "}":T.RBRACE,
        }
        if ch in table:
            self._next(); return Token(table[ch], ch, l, c)

        self._next()
        self._err(f"Carácter ilegal '{ch}'")
        return Token(T.ERROR, ch, l, c, "Carácter ilegal")

    def scan_all(self) -> List[Token]:
        out=[]
        while True:
            t = self.next_token()
            out.append(t)
            if t.type == T.EOF: break
        return out

# ============================== GRAMÁTICA (ESPAÑOL) – FACTORIZADA ====================
EPS = "ε"
G: Dict[str, List[List[str]]] = {
    "Programa"           : [["DeclaraciónClase"]],
    "DeclaraciónClase"   : [[T.CLASS, "id", T.LBRACE, "ListaMiembros", T.RBRACE]],

    "ListaMiembros"      : [["Miembro","ListaMiembros"], [EPS]],
    "Miembro"            : [["Tipo", "id", "MiembroP"]],
    "MiembroP"           : [[T.LPAREN, "ListaParámetros", T.RPAREN, "Bloque"], [T.SEMI]],

    "DeclaraciónVariable": [["Tipo","id", T.SEMI]],
    "DeclaraciónMétodo"  : [["Tipo","id", T.LPAREN, "ListaParámetros", T.RPAREN, "Bloque"]],

    "ListaParámetros"    : [["Parámetro","RestoParámetros"], [EPS]],
    "RestoParámetros"    : [[T.COMMA,"Parámetro","RestoParámetros"], [EPS]],
    "Parámetro"          : [["Tipo","id"]],

    "Bloque"             : [[T.LBRACE,"ListaSentencias",T.RBRACE]],

    "ListaSentencias"    : [["Sentencia","ListaSentencias"], [EPS]],
    "Sentencia"          : [["DeclaraciónVariable"], ["Retorno"], ["id", "SentP"]],
    "SentP"              : [[T.ASSIGN, "Expresión", T.SEMI],
                            [T.LPAREN, "ListaArgumentos", T.RPAREN, T.SEMI]],

    "Asignación"         : [["id", T.ASSIGN, "Expresión", T.SEMI]],
    "Retorno"            : [[T.RETURN, "Expresión", T.SEMI]],
    "Llamada"            : [["id", T.LPAREN, "ListaArgumentos", T.RPAREN]],

    "ListaArgumentos"    : [["Expresión","RestoArgumentos"], [EPS]],
    "RestoArgumentos"    : [[T.COMMA,"Expresión","RestoArgumentos"], [EPS]],

    "Expresión"          : [["Término","ExpresiónP"]],
    "ExpresiónP"         : [[T.PLUS,"Término","ExpresiónP"], [T.MINUS,"Término","ExpresiónP"], [EPS]],
    "Término"            : [["Factor","TérminoP"]],
    "TérminoP"           : [[T.STAR,"Factor","TérminoP"], [T.SLASH,"Factor","TérminoP"], [EPS]],

    "Factor"             : [["id"], ["number"], [T.LPAREN,"Expresión",T.RPAREN]],
    "Tipo"               : [[T.INT], [T.VOID]],
}
NONTERMS: Set[str] = set(G.keys())
TERMS: Set[str] = set([
    T.CLASS,T.INT,T.VOID,T.RETURN,"id","number",
    T.PLUS,T.MINUS,T.STAR,T.SLASH,T.LT,T.GT,T.EQEQ,T.ASSIGN,
    T.COMMA,T.SEMI,T.LPAREN,T.RPAREN,T.LBRACE,T.RBRACE,T.EOF
])
def is_nonterm(x:str)->bool: return x in NONTERMS

# ============================== FIRST / FOLLOW ======================================
def first_sets()->Dict[str, Set[str]]:
    first = {A:set() for A in NONTERMS}
    changed=True
    while changed:
        changed=False
        for A, rhss in G.items():
            for rhs in rhss:
                all_eps=True
                for X in rhs:
                    fX = first[X] if is_nonterm(X) else {X}
                    f_no = {t for t in fX if t!=EPS}
                    if not f_no.issubset(first[A]):
                        first[A]|=f_no; changed=True
                    if EPS not in fX:
                        all_eps=False; break
                if all_eps and EPS not in first[A]:
                    first[A].add(EPS); changed=True
    return first

def first_of_seq(seq: List[str], first: Dict[str,Set[str]])->Set[str]:
    if not seq: return {EPS}
    out=set(); all_eps=True
    for X in seq:
        fX = first[X] if is_nonterm(X) else {X}
        out |= {t for t in fX if t!=EPS}
        if EPS not in fX: all_eps=False; break
    if all_eps: out.add(EPS)
    return out

def follow_sets(first: Dict[str,Set[str]])->Dict[str, Set[str]]:
    follow = {A:set() for A in NONTERMS}
    follow["Programa"].add(T.EOF)
    changed=True
    while changed:
        changed=False
        for A, rhss in G.items():
            for rhs in rhss:
                for i, B in enumerate(rhs):
                    if not is_nonterm(B): continue
                    beta = rhs[i+1:]
                    fbeta = first_of_seq(beta, first)
                    add = {t for t in fbeta if t!=EPS}
                    if not add.issubset(follow[B]):
                        follow[B]|=add; changed=True
                    if EPS in fbeta:
                        if not follow[A].issubset(follow[B]):
                            follow[B]|=follow[A]; changed=True
    return follow

# ============================== TABLA LL(1) =========================================
def build_ll1_table()->Tuple[Dict[str,Dict[str,List[str]]], List[str]]:
    table = {A:{} for A in NONTERMS}
    conflicts = []
    f = first_sets(); fo = follow_sets(f)

    def first_rhs(rhs: List[str])->Set[str]:
        out=set(); all_eps=True
        for X in rhs:
            fX = f[X] if is_nonterm(X) else {X}
            out |= {t for t in fX if t!=EPS}
            if EPS not in fX: all_eps=False; break
        if all_eps: out.add(EPS)
        return out

    for A, rhss in G.items():
        for rhs in rhss:
            FR = first_rhs(rhs)
            for a in (FR - {EPS}):
                if a in table[A]:
                    conflicts.append(f"Conflicto en M[{A},{a}]: '{' '.join(table[A][a])}' vs '{' '.join(rhs)}'")
                else:
                    table[A][a] = rhs
            if EPS in FR:
                for b in fo[A]:
                    if b in table[A]:
                        conflicts.append(f"Conflicto en M[{A},{b}]: '{' '.join(table[A][b])}' vs '{' '.join(rhs)}'")
                    else:
                        table[A][b] = rhs
    return table, conflicts

# ============================== PARSER + ÁRBOL ======================================
@dataclass
class Node:
    sym: str
    children: List['Node']
    def add(self, child:'Node'): self.children.append(child)

def tok2term(tok: Token)->str:
    m = {
        T.CLASS:T.CLASS, T.INT:T.INT, T.VOID:T.VOID, T.RETURN:T.RETURN,
        T.ID:"id", T.NUMBER:"number",
        T.PLUS:T.PLUS, T.MINUS:T.MINUS, T.STAR:T.STAR, T.SLASH:T.SLASH,
        T.LT:T.LT, T.GT:T.GT, T.EQEQ:T.EQEQ, T.ASSIGN:T.ASSIGN,
        T.COMMA:T.COMMA, T.SEMI:T.SEMI,
        T.LPAREN:T.LPAREN, T.RPAREN:T.RPAREN, T.LBRACE:T.LBRACE, T.RBRACE:T.RBRACE,
        T.EOF:T.EOF
    }
    return m.get(tok.type, "?")

class Parser:
    def __init__(self, tokens: List[Token], table: Dict[str,Dict[str,List[str]]]):
        self.tokens = tokens
        self.pos = 0
        self.table = table
        self.errors: List[dict] = []   # [{phase,line,col,msg}]

    def LA(self, k=0)->Token:
        j = self.pos + k
        return self.tokens[j] if j < len(self.tokens) else self.tokens[-1]

    def _err(self, tok: Token, msg: str):
        self.errors.append({"phase":"Sintáctico","line":tok.line,"col":tok.col,"msg":msg})

    def parse(self)->Node:
        stack: List[str] = ["$", "Programa"]
        nstack: List[Node] = [Node("$",[]), Node("Programa", [])]
        root = nstack[-1]

        while stack:
            X = stack.pop()
            node = nstack.pop()
            aTok = self.LA(0)
            a = tok2term(aTok)

            if X not in NONTERMS:
                if X == a:
                    node.add(Node(f"'{aTok.lexeme}'", []))
                    self.pos += 1
                elif X == EPS:
                    node.add(Node("ε", []))
                else:
                    self._err(aTok, f"Se esperaba '{X}' y llegó '{aTok.lexeme}'")
                    node.add(Node(f"<insertar:{X}>", []))
                continue

            row = self.table.get(X, {})
            rhs = row.get(a)
            if rhs:
                childs = [Node(s, []) for s in rhs]
                for i in range(len(rhs)-1, -1, -1):
                    stack.append(rhs[i]); nstack.append(childs[i])
                for ch in childs: node.add(ch)
            else:
                self._err(aTok, f"No existe producción para [{X},{a}]")
                self.pos += 1
                if self.pos >= len(self.tokens): break
                stack.append(X); nstack.append(node)

        return root

# ============== Compactación del árbol (para versión legible) =======================
COMPACT_DROP = {"ε", ";", "(", ")", "{", "}", ","}
COMPACT_SHOW_TERMS = {"id", "number", "+", "-", "*", "/", "=", "return"}
COMPACT_SHOW_NT = {
    "DeclaraciónClase", "DeclaraciónMétodo", "Bloque",
    "Sentencia", "Asignación", "Retorno", "Llamada",
    "DeclaraciónVariable", "Expresión", "Término", "Factor"
}

def _label_is_terminal(label: str) -> bool:
    return label.startswith("'") and label.endswith("'")

def compact_tree(n: Node) -> Node | None:
    out = Node(n.sym, [])
    for c in n.children:
        cc = compact_tree(c)
        if cc is not None:
            out.children.append(cc)

    if n.sym in COMPACT_DROP:
        return None
    if _label_is_terminal(n.sym):
        return out
    if n.sym not in COMPACT_SHOW_NT and n.sym not in COMPACT_SHOW_TERMS:
        if len(out.children) == 0:
            return None
        if len(out.children) == 1:
            return out.children[0]
    if n.sym in COMPACT_SHOW_TERMS:
        return out
    return out

# ============================== ORQUESTA / ARCHIVOS =================================
class Analyzer:
    def __init__(self, workdir="."):
        self.workdir = os.path.abspath(workdir)
        self.graphviz_error = ""

    def run(self, program_text: str)->dict:
        # 1) Léxico
        lex = Lexer(program_text)
        toks = lex.scan_all()

        # 2) Tabla
        table, conflicts = build_ll1_table()

        # 3) Parser
        parser = Parser(toks, table)
        tree = parser.parse()

        # 4) Errores combinados (para HTML y archivo)
        errors: List[dict] = []
        errors.extend(lex.errors)
        errors.extend(parser.errors)
        if conflicts:
            for c in conflicts:
                errors.append({"phase":"Tabla LL(1)","line":0,"col":0,"msg":c})

        # 5) Guardar errores.txt
        errors_path = os.path.join(self.workdir, "errores.txt")
        with open(errors_path, "w", encoding="utf-8") as f:
            if not errors:
                f.write("Sin errores.\n")
            else:
                for e in errors:
                    if e["line"]>0:
                        f.write(f"[{e['phase']}] línea {e['line']}, col {e['col']}: {e['msg']}\n")
                    else:
                        f.write(f"[{e['phase']}] {e['msg']}\n")

        # 6) Tabla LL(1) a archivo
        terms = sorted(list(TERMS))
        table_path = os.path.join(self.workdir, "tabla_transicion.txt")
        with open(table_path, "w", encoding="utf-8") as f:
            f.write("TABLA LL(1)\nNT\\t" + "\t".join(terms) + "\n")
            for A, row in table.items():
                f.write(A + "\t")
                for t in terms:
                    rhs = row.get(t)
                    f.write((" " if rhs is None else " ".join(rhs)) + "\t")
                f.write("\n")

        # 7) DOTs (completo y compacto)
        dot_path = os.path.join(self.workdir, "arbol.dot")
        self._write_dot_file(tree, dot_path)
        dot_compact_path = os.path.join(self.workdir, "arbol_compacto.dot")
        tree_compact = compact_tree(tree)
        self._write_dot_file(tree_compact, dot_compact_path)

        # 8) PNGs con diagnóstico
        png_path = ""
        png_compact_path = ""
        self.graphviz_error = ""
        if GRAPHVIZ_OK:
            try:
                if not shutil.which("dot"):
                    raise RuntimeError("No se encontró el ejecutable 'dot' en PATH.")

                g = Digraph(format="png"); self._emit_dot(tree, g)
                g.render(filename="arbol", directory=self.workdir, cleanup=True)
                png_path = os.path.join(self.workdir, "arbol.png")

                gc = Digraph(format="png"); self._emit_dot(tree_compact, gc)
                gc.render(filename="arbol_compacto", directory=self.workdir, cleanup=True)
                png_compact_path = os.path.join(self.workdir, "arbol_compacto.png")
            except Exception as ex:
                self.graphviz_error = f"{type(ex).__name__}: {ex}\n{traceback.format_exc()}"
                with open(os.path.join(self.workdir, "graphviz_error.txt"), "w", encoding="utf-8") as fe:
                    fe.write(self.graphviz_error)

        return {
            "error_count": len(errors),
            "errors": errors,
            "errors_path": errors_path,
            "table_path": table_path,
            "dot_path": dot_path,
            "png_path": png_path,
            "dot_compact_path": dot_compact_path,
            "png_compact_path": png_compact_path,
            "gv_error": self.graphviz_error
        }

    def _write_dot_file(self, root, path):
        lines = ["digraph G {", '  node [shape=box, fontname="Consolas"];']
        counter = {"i":0}
        def emit(n, parent=None):
            my = counter["i"]; counter["i"] += 1
            label = n.sym.replace('"','\\"')
            lines.append(f'  n{my} [label="{label}"];')
            if parent is not None:
                lines.append(f'  n{parent} -> n{my};')
            for c in n.children:
                emit(c, my)
        emit(root, None)
        lines.append("}")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

    def _emit_dot(self, root, g:Digraph):
        counter={"i":0}
        def emit(n, parent=None):
            my = f"n{counter['i']}"; counter["i"]+=1
            g.node(my, n.sym)
            if parent is not None: g.edge(parent, my)
            for c in n.children: emit(c, my)
        emit(root, None)

# ============================== FLASK UI (estilo + tabla sin 'Mensaje') ==============
HTML = """
<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<title>Analizador</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{
  --bg1:#0f172a; --bg2:#111827; --card:#111827; --muted:#9ca3af; --text:#e5e7eb;
  --primary:#22d3ee; --primary-2:#06b6d4; --danger:#ef4444; --ok:#22c55e;
}
*{box-sizing:border-box}
body{
  margin:0; min-height:100vh; color:var(--text);
  background: radial-gradient(1200px 600px at 10% 10%, #1e293b 0, transparent 60%),
              radial-gradient(1200px 600px at 90% 30%, #0ea5e9 0, transparent 55%),
              linear-gradient(135deg, var(--bg1), var(--bg2));
  font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, Arial;
}
.container{ max-width:1100px; margin:40px auto; padding:0 20px; }
.header{ display:flex; align-items:center; justify-content:space-between; gap:16px; }
.brand{ display:flex; align-items:center; gap:12px; }
.logo{
  inline-size:42px; block-size:42px; border-radius:12px;
  background: conic-gradient(from 0deg, var(--primary), var(--primary-2), #3b82f6, var(--primary));
  box-shadow: 0 8px 40px rgba(34,211,238,.35);
}
.title{ font-weight:700; font-size:clamp(18px,2.2vw,26px); letter-spacing:.5px; }
.card{
  margin-top:22px; background:rgba(17,24,39,.75); border:1px solid rgba(255,255,255,.06);
  border-radius:18px; padding:18px; backdrop-filter: blur(6px);
  box-shadow: 0 10px 30px rgba(0,0,0,.35);
}
textarea{
  width:100%; height:320px; resize:vertical;
  background:#0b1020; color:#e5e7eb; border:1px solid rgba(255,255,255,.08);
  border-radius:12px; padding:14px; line-height:1.45;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace;
  font-size:14px; outline:none;
}
.btns{ display:flex; gap:12px; flex-wrap:wrap; margin-top:14px; }
.btn{
  appearance:none; border:none; cursor:pointer; font-weight:600; letter-spacing:.3px;
  padding:10px 16px; border-radius:12px; transition:transform .08s ease, box-shadow .2s ease, background .2s;
}
.btn-primary{
  background: linear-gradient(135deg, var(--primary), var(--primary-2));
  color:#08121f; box-shadow: 0 6px 20px rgba(34,211,238,.35);
}
.btn-primary:hover{ transform: translateY(-1px); }

.table{
  width:100%; border-collapse: collapse; margin-top:12px; font-size:14px;
}
.table th, .table td{
  border:1px solid rgba(255,255,255,.08); padding:8px 10px; text-align:left;
}
.table th{ background:#0b1020; color:#cbd5e1; }
.row-bad{ background: rgba(239,68,68,.08); }

.alert{ margin-top:10px; padding:12px; border-radius:12px; }
.alert-danger{ background: rgba(239,68,68,.12); border:1px solid rgba(239,68,68,.35); color:#fecaca; }
.alert-ok{ background: rgba(34,197,94,.15); border:1px solid rgba(34,197,94,.35); color:#bbf7d0; }

.links a{ color:#93c5fd; text-decoration:none; margin-right:14px; }
.links a:hover{ text-decoration:underline; }

.footer{ color:var(--muted); font-size:12px; margin-top:16px; }
</style>
</head>
<body>
  <div class="container">
    <div class="header">
      <div class="brand">
        <div class="logo"></div>
        <div class="title">Analizador Lexico, Lenguajes formales y automatas</div>
      </div>
      {% if result %}
        <div class="alert {{ 'alert-danger' if result.error_count else 'alert-ok' }}">
          {% if result.error_count %} Se encontraron {{result.error_count}} error(es). {% else %} Sin errores. {% endif %}
        </div>
      {% endif %}
    </div>

    <div class="card">
      <form method="post" action="/analyze">
        <textarea name="src" placeholder="class Demo { int x; void main(){ x = 2 + 3*(4+5); return 0; } }">{{sample}}</textarea>
        <div class="btns">
          <button class="btn btn-primary" type="submit">Analizar</button>
        </div>
      </form>

      {% if result %}
        <div class="links" style="margin-top:14px;">
          <a href="/download?path={{result.errors_path}}">errores.txt</a>
          <a href="/download?path={{result.table_path}}">tabla_transicion.txt</a>
          <a href="/download?path={{result.dot_path}}">arbol.dot</a>
          <a href="/download?path={{result.dot_compact_path}}">arbol_compacto.dot</a>
          {% if result.png_path %}<a href="/download?path={{result.png_path}}">arbol.png</a>{% endif %}
          {% if result.png_compact_path %}<a href="/download?path={{result.png_compact_path}}">arbol_compacto.png</a>{% endif %}
        </div>

        {% if result.errors and result.errors|length > 0 %}
          <table class="table">
            <thead><tr><th>Tipo</th><th>Línea</th><th>Columna</th></tr></thead>
            <tbody>
              {% for e in result.errors %}
                <tr class="row-bad">
                  <td>{{e.phase}}</td>
                  <td>{{e.line}}</td>
                  <td>{{e.col}}</td>
                </tr>
              {% endfor %}
            </tbody>
          </table>
        {% endif %}

        {% if result.png_compact_path %}
          <div class="alert alert-ok" style="margin-top:14px;">Árbol compacto:</div>
          <div style="margin-top:10px;">
            <img src="/download?path={{result.png_compact_path}}" style="max-width:100%; border-radius:12px; border:1px solid rgba(255,255,255,.08)" />
          </div>
        {% elif result.png_path %}
          <div class="alert alert-ok" style="margin-top:14px;">Árbol completo:</div>
          <div style="margin-top:10px;">
            <img src="/download?path={{result.png_path}}" style="max-width:100%; border-radius:12px; border:1px solid rgba(255,255,255,.08)" />
          </div>
        {% elif result.gv_error %}
          <div class="alert alert-danger" style="margin-top:14px;">
            No se pudo generar el PNG de Graphviz:
          </div>
          <pre>{{result.gv_error}}</pre>
        {% endif %}
      {% endif %}
    </div>

    <div class="card" style="margin-top:18px;">
      <div style="opacity:.9; font-weight:700; margin-bottom:8px;">Gramática (LL(1) en español)</div>
      <pre>{{grammar}}</pre>
    </div>

    <div class="footer">Jose Rodrigo Peñate Ortiz - 1134324</div>
  </div>
</body>
</html>
"""

app = Flask(__name__)
analyzer = Analyzer(workdir=".")

@app.get("/")
def index():
    sample = "class Demo { int x; int suma(int a, int b){ return a + b; } void main(){ x = 2 + 3*(4+5); return 0; } }"
    return render_template_string(HTML, sample=sample, result=None, grammar=_pretty_grammar())

@app.post("/analyze")
def analyze():
    src = request.form.get("src", "")
    res = analyzer.run(src)
    return render_template_string(HTML, sample=src, result=res, grammar=_pretty_grammar())

@app.get("/download")
def download():
    path = os.path.abspath(request.args.get("path",""))
    if not path.startswith(os.path.abspath(".")) or not os.path.exists(path):
        return "Not found", 404
    return send_file(path)

def _pretty_grammar()->str:
    return "\n".join(f"{A} -> {' '.join(rhs)}" for A, rhss in G.items() for rhs in rhss)

if __name__ == "__main__":
    # pip install flask graphviz   &&   dot -V
    app.run(debug=True, port=5000)
