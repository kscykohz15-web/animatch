# -*- coding: utf-8 -*-
u"""字幕の色分け（仕上げ.py ㊲）

■ 本人の指定（2026-12-29）

  > 文字の見やすさ重視の色使いで、基本は今のまま、必要なところだけ色変える感じで、
  > フォントや文字の大きさは必ずそのまま固定にしてください。

■ 見ること
  ① 色の印を全部消すと、色分け「いいえ」の字幕と1文字も違わない
     （＝フォント・文字の大きさ・折り返しの位置・型の行は変えていない。動きの印も無い）
  ② 名前は主人公・ヒロインの正式名を、動画の中で初めて出たときだけ黄色。短い呼び名は白のまま
  ③ 雰囲気の言葉は1つの字幕に1か所まで。言葉の途中で色が切れない（切なさ／頬がゆるみ）
  ④ 同じ文の字幕が2枚続くときは2枚目も同じ色・色分け「いいえ」なら色の印は1つも無い
  ⑤ 作品の頭の1文（帯）には色分けがかからない
  ⑥ 色は黒いふちの上で読める明るさ（黒との明るさの差が7倍以上）
  ⑦ 見た目.txt の色分けの名前が、道具の既定の表（MITAME_KITEI）に全部ある（無いと黙って落ちる）
  ⑧ 本物の台本があれば、1作品あたりの色の数を数える（多すぎないか）
"""
from __future__ import print_function
import io, os, re, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.chdir(HERE)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
import make_slideshow as M

warui = []


def iu(ok, msg):
    print(u"%s %s" % (u"○" if ok else u"×", msg))
    if not ok:
        warui.append(msg)


W, H = 1920, 1080
mi0, _ = M.load_mitame(os.path.join(HERE, u"見た目.txt"))
size = max(24, int(round(min(W, H) / max(6.0, mi0[u"字幕の大きさ"]))))
sub_chars = int(mi0[u"字幕の1行"])
sub_lines = max(1, int(mi0[u"字幕の行数"]))


def kaku(cues, iro=u"はい", daiji=None):
    mi = dict(mi0)
    mi[u"字幕の色分け"] = iro
    d = tempfile.mkdtemp()
    p = os.path.join(d, "t.ass")
    M.write_ass(cues, p, W, H, u"IPAGothic", size, sub_chars, sub_lines,
                total=max(c[1] for c in cues) + 1, mi=mi, daiji=daiji)
    return io.open(p, encoding="utf-8").read()


def jimaku(ass):
    u"""ふつうの字幕（Def・Hook）だけ。帯（Obi）も同じ層 0 なので、型の名前で分ける。"""
    out = []
    for l in ass.split(u"\n"):
        if l.startswith(u"Dialogue: 0,") and l.split(u",")[3] in (u"Def", u"Hook"):
            out.append(l.split(u",,0,0,0,,", 1)[1])
    return out


IRO_TAG = re.compile(u"\\{\\\\c&H[0-9A-Fa-f]{6}&\\}")
KIIRO = M._iro_tag(mi0[u"色分けの名前の色"], u"FFF36B")

T = [u"物語は、",
     u"見た目で怖がられている高校生の主人公、高須竜児と、",
     u"小さくて気の強いヒロイン、逢坂大河が、",
     u"協力関係となるところから始まります。",
     u"本作の魅力は、竜児と大河、二人の掛け合いで、",
     u"思わずニヤニヤさせられます。",
     u"思わずニヤニヤさせられます。",
     u"いきなり飛び蹴りされるという最悪の出会いから、",
     u"笑いから切なさまでが詰まっていますので、",
     u"二人の時間に、見ているこちらまで頬がゆるみます。",
     u"そして高須竜児は、また大河と顔を合わせます。",
     u"本作は電撃文庫のライトノベルが原作となっており、",
     u"主人公の親友ポジまで完備されており、"]
cues = [(i * 2.0, i * 2.0 + 1.9, t) for i, t in enumerate(T)]
hai = kaku(cues, u"はい")
iie = kaku(cues, u"いいえ")
jh, ji = jimaku(hai), jimaku(iie)

# ① 色の印を消すと同じ
kesu = IRO_TAG.sub(u"", hai)
iu(kesu == iie, u"① 色の印を全部消すと、色分け「いいえ」の字幕と1文字も違わない（フォント・大きさ・折り返し・型の行は同じ）")
ugoki = [x for x in (u"\\fs", u"\\fn", u"\\fscx", u"\\fscy", u"\\t(", u"\\move", u"\\fad", u"\\frz", u"\\b1")
         if sum(j.count(x) for j in jh) != sum(j.count(x) for j in ji)]
iu(not ugoki, u"① 大きさ・フォント・動きの印は1つも足していない（%s）" % (u"・".join(ugoki) or u"なし"))
iu([l for l in hai.split(u"\n") if l.startswith(u"Style:")] == [l for l in iie.split(u"\n") if l.startswith(u"Style:")],
   u"① 字幕の型の行（フォント・大きさ・色・ふち）は同じ")

# ② 名前
iu(u"{\\c%s}高須竜児{" % KIIRO in jh[1] and u"{\\c%s}逢坂大河{" % KIIRO in jh[2],
   u"② 主人公・ヒロインの正式名は、初めて出た字幕で黄色（%s / %s）" % (jh[1][:30], jh[2][:30]))
iu(u"\\c" not in jh[4], u"② 短い呼び名（竜児・大河）は白のまま: %s" % jh[4][:30])
iu(u"\\c" not in jh[10], u"② 2回目に出た正式名は白のまま: %s" % jh[10][:30])
iu(u"\\c" not in jh[12], u"② 物語の段落の外の「主人公の○○」は名前にしない: %s" % jh[12][:30])

# ③ 雰囲気の言葉
n5 = len(IRO_TAG.findall(jh[7])) // 2
iu(n5 == 1 and u"いきなり{" in jh[7] and u"}最悪" not in jh[7],
   u"③ 1つの字幕に1か所まで（いきなり だけ・最悪 は白）: %s" % jh[7][:60])
iu(u"切なさ{" in jh[8] and u"切な{" not in jh[8], u"③ 言葉の途中で色が切れない（切なさ）: %s" % jh[8][:50])
iu(u"頬がゆるみ{" in jh[9], u"③ 言葉の途中で色が切れない（頬がゆるみ）: %s" % jh[9][:60])
iu(u"\\c" not in jh[11], u"③ 色を付ける言葉の無い字幕は今のまま: %s" % jh[11][:30])

# ④ 同じ文が2枚・いいえ
iu(jh[5] == jh[6] and u"ニヤニヤ{" in jh[5], u"④ 同じ文の字幕が2枚続くとき、2枚目も同じ色")
iu(not any(u"\\c" in j for j in ji), u"④ 色分け「いいえ」なら、色の印は1つも無い")

# ⑤ 作品の頭の1文（帯）
dj = kaku(cues, u"はい", daiji=[(2.0, 3.95, u"J.C.スタッフ", u"とらドラ！")])
djj = jimaku(dj)
iu(not any(u"見た目で怖がられている" in IRO_TAG.sub(u"", j) for j in djj)
   and all(u"\\c" not in l for l in dj.split(u"\n") if u",Daiji," in l and u"高須" in l),
   u"⑤ 作品の頭の1文（帯）には色分けがかからない（ふつうの字幕から外れたまま）")
oosaka = [j for j in djj if u"逢坂大河" in j]
iu(oosaka and u"{\\c%s}逢坂大河{" % KIIRO in oosaka[0] and not any(u"高須竜児{" in j for j in djj),
   u"⑤ 帯の間に出た名前は数えず、ふつうの字幕に出た名前だけに色が付く: %s" % (oosaka[0][:30] if oosaka else u"（無い）"))


# ⑥ 読める明るさ
def akarusa(rrggbb):
    def ch(v):
        c = int(v, 16) / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(rrggbb[i:i + 2]) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


iro_kazu = []
for k in (u"色分けの名前の色", u"色分けの可愛いの色", u"色分けの驚きの色", u"色分けの切ないの色"):
    v = mi0[k]
    sa = (akarusa(v) + 0.05) / 0.05
    iro_kazu.append(u"%s %s %.1f倍" % (k.replace(u"色分けの", u"").replace(u"の色", u""), v, sa))
    iu(sa >= 7.0, u"⑥ %s（%s）は黒いふちの上で読める明るさ（黒との差 %.1f倍・7倍以上）" % (k, v, sa))

# ⑦ 見た目.txt の名前が既定の表にある
txt = io.open(os.path.join(HERE, u"見た目.txt"), encoding="utf-8-sig").read()
namae = [l.split(u"\t")[0] for l in txt.split(u"\n") if l.startswith(u"色分け") or l.startswith(u"字幕の色分け")]
nai = [n for n in namae if n not in M.MITAME_KITEI]
iu(len(namae) >= 8 and not nai, u"⑦ 見た目.txt の色分けの名前 %d個が、道具の既定の表に全部ある（無いもの: %s）"
   % (len(namae), u"・".join(nai) or u"なし"))

# ⑧ 本物の台本（作業場所の final にあれば）
honmono = os.path.join(HERE, u"..", u"final", u"最高のラブコメアニメ20選_字幕用_最終版.txt")
if os.path.exists(honmono):
    t = io.open(honmono, encoding="utf-8-sig").read()
    cc = [c for d in t.split(u"\n") if d.strip() for c in M.kugiri(d.strip())]
    hh = jimaku(kaku([(i * 2.0, i * 2.0 + 1.9, c) for i, c in enumerate(cc)]))
    iro_jimaku = [j for j in hh if u"\\c" in j]
    iu(len(iro_jimaku) <= 20 * 4 + 6,
       u"⑧ ラブコメ20選: 字幕 %d枚のうち色が付くのは %d枚（1作品あたり4枚まで・はじめにとおわりに込み）"
       % (len(hh), len(iro_jimaku)))
else:
    print(u"… ⑧ 本物の台本が無いので、色の数は数えません")

print(u"")
if warui:
    print(u"落ちました。%d件:" % len(warui))
    for x in warui:
        print(u"  ・" + x)
    sys.exit(1)
print(u"全部通りました。（色: %s）" % u" / ".join(iro_kazu))
