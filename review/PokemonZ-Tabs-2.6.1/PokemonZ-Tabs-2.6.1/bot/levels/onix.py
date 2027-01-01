"""Onix, by its whole picture.

It is three tiles wide and hides whoever stands behind it, and its grays are those of the mountain wall. On 2026-12-31 from
19:32:21 on it counted as nobody, or its horn as somebody one tile behind, and a fight took six minutes."""
import base64
import zlib
from functools import lru_cache

import numpy as np
from scipy import ndimage

GRAYS=np.array(((81,73,73),(131,123,123),(189,180,180),(222,213,213)),dtype=np.int16)
SHAPES=(            # height and width, left edge from the middle of the tile when it faces left and right, top edge, picture
    (68,76,-42,-42,-75,
     'c-pO)33B8h3`Mp0{%0Pv0!DJk%uuOp-G2Uvuf+{;zi2Fk|FMwxc^>{BJVVK1{-PmWppqrH7KZq<?7@1T71msV4EQTqW3^Eu_!fqOV%k~'
     'FCDaHbU1+FhgK^6u`6@tmY(q7({mK`tbC)yLL$tsGm#o&%@Y>~aY=boxC(SH2<aVd@61Jg~B_UH<GW$)+-AfdcvgCe-v0NIfW#O_**D#'
     'iN&shN@*Y?Gl!k$N50?Hcqpn!$T{65VdaS=vjM`S3H!VoNhQJ|Rm(iFl>oo!<Lmv$CS7JiqxU=2m4>ctXxs3Q0U%TlO;eN;rhAW?(m*?'
     '8;{4K)n;rAtHL4v)mv+_ux0ETeN{eT(vd4OzYiT41`|{w|cMjlaG{c1NJrL3pDq0(u@AhA)<UL#;k`;em3TS6PEqEc6>KS0xKzW9b$>n'
     '<~EsYE==iINp#oS*7=7|8iVA%j(*)xkXmM@N6BxaX@=?5ca=<71fN2HpCdVJOcgtlQOYNR-()oiw^%<Q3R3jYR4Y6v0(dQS7}NkE=T-E'
     '(HF}s0g#1=z-e&I0g_(HA~^KmyaK%i&FsW?CgK!LnBj&uY5ZTC3BJ;5H`k^MY*!F=U*4&$3@u%2mS|rB1{tH{jmol=u2~}C^h7o5V4@O'
     'sR4%kG;U0vPwS`Jvy<l0d)3|%|j~!?&MepOB5vx(;+dXqAPLO>vjH+7%B0IsE%&Vbo7zvoy$buCwG!9LcOg8+?PH-I0p|?Kl2o(W!$tX'
     '2&l4>(dRt!qrvkWi$epiKx<q33}k8%_V6G5FC#v0*@&UB(gD&jh|Vz*D3=+n{_Yb%VA{$*Fkhh{e~STdMxtWFcL%}|`(_g!fYS<oG$xE'
     '?vP_GImYGgKva36_*VXBDc(Yg?9lpup-W+BkH!F^Sgovu@1#(d5s_Up_Yv7cNhrmH8xImk-*EyrK%vBizZ-kVpS1suo6*yJJbIc}j07`'
     'Z`*qA0aH}0>`ODtun1IE1xoB&ci-a_!wY)7p_^XFv!u(s@H6S*O3pFP3zHK=9mpt-S6FH<#bjEt5oqB!F8~rYb>L_@6lQJv6{j6*x<r|'
     'x<}ry>`^FXb&cVtHN&-z2Y<)X4<|fL{t*SRb*nkU9;83pnG)&'
    ),
    (71,92,-49,-49,-78,
     'c-pm?33B8h3`Mp0{%0Pv0$xD$%uq>HCv88=($@k2^+jzV{Evmi*LCs#;2T;N^FO8|C0p=#aASpiT_e0mM+Q7HyREX<3D$<ApqXZN5l&x'
     '*lgiG}*97M>`_*tV7c&DPvwh?r*e~$3vb~hR1E1`2!ol4u-2si=7AM^#-d?9F-n-!=TG`@qrROv1PMO0wpqZ2{&o`{)ep_WWj$Sbv+Y;'
     '?NJK*HDpRfnRFHt2ZyFHTv9xC_e7JY)F;bampG)dtLw!kUSO!d;7hGUT1Tep7`jfPWa>zDPikIrruyV)~aaA9>*mj3Y@+f)8#I67J#R0'
     '*lypJ-tl`T<8nlZdIzM!O7Me1Vo?W#LV>K1>x!1-1pPUDs@P5fBY<T>*Ert9`E*y+yo1pwh+3?tp`N9PLG`TGW?Tez4$y&OV0zO))*C('
     '5X*SZk-MA#*XT>HCw!_ap~-Yn|?-g>b}Abv=})$U=ZKbUL&F!{v8@5d^EFF8SwPBJ#g^Yy3GTlzvdHmXPX3_4!C7AMg~p}kDu9W%N@$c'
     'me2+V98;yU<8m)2LrRs<uWXaxFoap7n^Ni<O%wZW@9k#PE{Y|#<V>;$EkFDmE>X1Cg&mu)3yO@azmbmc!nWGFWlNULcBhZuZo)(-d@~~'
     't4o6ttaKsiv9~%6WE}{=aoE~3x1+<>+i3tes5k^f(PPR#9vqxf+3Qo1@4XwO@d;09r<nEy_S-Y>*SiZOie;G&b+RwTNuM;_Yvn*6W@7k'
     '%l1=@#OZ)1h}`UuHFSc68kVN~{T)h-e6O1M>%ExTXxQcyqGRAP^f15<%3yPHm;de_-qEuTyFteI$7-_%D%US;q_*>n!sYnzFED$jB201'
     'cbMBc~6XwP(W~S%q=HdYQ9#Wt)b1YmWwNlxPF>?$m_KoAS<Xt8ciz-En%XHJtgZ8j}Vck7Q(nNuqIG`vA|_6objiru_Z{O)Q45wLMOHC'
     'yOR=FZ=<=hljG&#vC(0a^=TEPsvL5{UPefT)ek=S1UTusW+U>myJ7qcGeqs?wt|gZ`d(90DHe2CSW>L$E3iazG~IXO{}+m{P75w{4le#'
     'b-c@M|F6F8!Hjtn<HQq&Pd}rBZKnl5od}0L=wp-#cTcH}KP2K?dUWC8eN*(;XZLX1&;B#?qb%X{;ko_*exMU%'
    ),
    (74,70,-44,-34,-73,
     'c-rNd$ztRn3`A8D|NqT{R=~zv=Q!k$q-{T=Qb|A))nI`BKDhl)6z&5rDOXp((pr;OByNHmhz^lQ&J_h*6a_tCa7}4##^49aI+Z?d)#(A'
     'v6wU!ac%|H6lrk|yQqW!+3r3zOIhjRHeYalwNa+u)uV(wCX2(p=6f9zjDMa>}xMilucPX;V+-8bMXsk1li0j6CFd_A~-QDNalOvMJGK^'
     'P($fflx(PEv-MSz27WL#M44L6h?aaX_}?!{xHeA7Qp#&txUqR$z{<Ix8N6NM5YS4mP!m<%%Rv^WNY33&|{O^BR=2ts*SFv703UBBv2%~'
     'IqLe;tRgNL9L60l`Hy)Tp9?gdT}O%)}|`!OdjYYi){}Gc(a}bC9RZ?mUIlxQv>Z8ViQt)xal(C&&QJ7>wb|r)(%_ZEa<3K;V-Z6mp>rv'
     'r;6BwT-r9nT_nwAs~)C@}aMKOkCCKwO2Eu4dvutH2vvAYtfvuLW)9Vz_Wk*%bQ1~f7$W~tP0aiK~UDIuq&*sos`k|B28pjM=7%gq}HyU'
     'jBE%(2a45NmDRBz5yDzFs-XSFgJLexKdNV)tScM=jb53q<*b_2!Z~zYWtps-N-ZCnDJw)|EtRXp|4j?7;@VUaQif%>&WO7;ETy>=bOeR'
     'LnA%g`CT=K^Jq3-eAS2l_b+`FOqj0P*8;Y2=aE7<rX#C?Ipdf`gEM~skaWvIfL8eq9mg!px)!L~ygk>f>z>rh#;T<Hspzq+#ngz496vf'
     'lDTcK&P{?V4vFcNdpeK(<#DV?HDkTzD^o1MqSL{pNfvcB*1F}gaw?BuT~VgH}b7+D#q>#ye)cQy7D^~Z~;bjR`74IL=}UMR)6rP)+yQs'
     'n7?Va}abgfqqV6VIY(a|+722I<XIoYHLLxeLED=uOsg3s42O&ZJ}ToFJOcRya3)Rppr?c_xs3YkHYxaQ6P4Z8f0hL#<dtXcu1bF7V<^D'
     '?FR!+-h%I&2U`oTjd1F{n@j&eUoNgB{w}0lPM$?;foRvitoDB9lm!*ZiXE5>=tivr7e&BxUb{S+D6}=j@23p*RhNE<#$J@W1~IoVkYI4'
     'C=<mx5%NozI%3f4<~d}^uMBcdU;3{dta#d<!PEPFE%5uNBgIdYsc8NTNlyJ*#y|g27Ap'
    ),
    (77,85,-47,-47,-78,
     'c-rll$+qJv3`KP${{Nc`wLoGMe3LhO+(Bhk>>Z)zNI+DJ0s8sk_CIv@eP4JE-F*v|)|xy8a}#`E>JoW^-9f<xRqi<zduVGj72iWwL;E`'
     'QY~TF~<y=7bsPGCsqbhVkiezMZ1xs6~@&GzaUE-p48C|}C8e@T~t;VhYqK8l{Q4#Ylg`MK5y0~f^{CJYv3>ArRiD4z-NBf6G#6Q`q-EJ'
     'r;(;%o`t|BKDU>PMQ)CddVTpFn*y7BtSGpJ@G6-kp*SLLhyY9f!e-=PXIXl&g$f(c5($&`cevlgj3P{vEK>A_?I74)N_J!2e-*stR8LR'
     'E*GTm6{>d2SYbXSyL=5kh)YU5#Mk^VX?RZ5<Mx98{#80o7u_)>d|@Ae6T_Bc4))Tn4pojK0}><0_t{)_S2*I72PjL~CLW?n(tFOWEp!W'
     'eY`XtEjiZgzt0Seu{Sl^bRULO40^8id{15G(q+G%!MexyZ+-2;L@HDkF>WxaSh#+6`KC_rE+2!yD}$e^uURF7pPu&kT9~@kOHj1qBkf4'
     'dS@t8XkC9<k&SN?K%aEylvnR|uhmzr45@cQZ_pHpQiFR@LBz;2S_=6Jtx+IDwQK#Vx*WS7ZDiDvf2cvlK0B7~HHFE#j#O6`%XX?wPVaK'
     'I0gEPX2P$@BTQQ@IoJ^~1j_xw0!=*%p2QZK>d0>7~Vn}xErEIU_#HJ~cRWd34+bjONIDq;%2S<8qiY>l9D_(aZpP)+heY-}JC+cOo_=C'
     '}Ew@{~MDn+VZW*~}L)J;Dbjea{OJcEX!$+k~=G3TE66LU6~Zk}`rDX1sF$<(*^`%JygxTgzaoF4Pq_s7<p(x)@aPoOO`<0r^5277kkH&'
     '+-Klg57m<)1;3x>#cRi#rP;7cu+{ss)V3<4m!Ip8cY00!`<XEt5}97;#jahn5W#N5=u3Sz^2l=td#>SEn~O(Pr%|c>hKSJdVN$s%d!V%'
     'Is`(l*LTbZOq*Z7~=qaW_C~J;a@f#1Y^KB3B7tLyZw#3;PxGtgq;`E)J=vW&T0?pQ+P?ytMYkx{}*=vsKIR92763Q2<e#^<h=(d{^6__'
     'pk_FC=o6^4YV+2|qm%G-dOOOZOK6y62Wku|{h?KZvxO8?4aK-$py%SsaaUMPIpNc%=Yoy8>w^6a6#cye1k`SRlr`!bz~39-a4AiwFQIn'
     '76P5HUre?sDhU3_~Mg9Y@6&K9'
    ),
)


@lru_cache(1)
def shapes():
    """[(picture, left, top)]: 0 is nothing, 1 to 4 the gray of each pixel. Standing and walking, seen from the front and behind."""
    found=[]
    for high,wide,left,right,top,packed in SHAPES:
        picture=np.frombuffer(zlib.decompress(base64.b85decode(packed)),np.uint8).reshape(high,wide)
        found+=[(picture,left,top),(picture[:,::-1],right,top)]
    return found


def grays(frame):
    """Which of its four grays every pixel of the board has, 0 for none."""
    pixels=np.asarray(frame.convert("RGB"))[:446,:828]
    found=np.zeros(pixels.shape[:2],dtype=np.uint8)
    # Every third pixel of every third row first: nearly all pictures hold too few, and this is asked about each of them.
    if sum(int((np.abs(pixels[::3,::3].astype(np.int16)-gray).max(2)<=2).sum()) for gray in GRAYS)<70:
        return found
    y,x=np.nonzero((pixels[...,0]-np.uint8(79)<=145)&(pixels[...,0]-pixels[...,2]-np.uint8(5)<=6))
    some=pixels[y,x].astype(np.int16)
    for number,gray in enumerate(GRAYS,1):
        fits=np.abs(some-gray).max(1)<=2
        found[y[fits],x[fits]]=number
    found[:26]=0
    found[378:,:366]=0
    return found


_KNOWN={}


def find(frame):
    """Every Onix on the board, see search. The same picture is asked about many times."""
    key=frame.size,zlib.adler32(frame.tobytes())
    if key not in _KNOWN:
        if len(_KNOWN)>=6:
            _KNOWN.pop(next(iter(_KNOWN)))
        _KNOWN[key]=search(frame)
    return _KNOWN[key]


def foes(frame):
    """Those on a tile of their own, described as the other searches do. In its own turn it stands in the middle."""
    found=[]
    for one in find(frame):
        if (one["du"],one["dv"])==(0,0) or one["off"]>.2:
            continue
        high,wide=one["shape"].shape
        found.append(dict(du=one["du"],dv=one["dv"],x=476+32*(one["du"]-one["dv"]),y=240+16*(one["du"]+one["dv"]),
                          n=int((one["shape"]>0).sum()),size=(wide,high),sig=[tuple(map(int,gray)) for gray in GRAYS],
                          large=True,whole="onix",box=(one["left"],one["top"],one["left"]+wide,one["top"]+high)))
    return found


def part_of(one,body):
    """Whether this body is a piece of it: inside its picture and of its grays. Its horn was taken for somebody."""
    if (one["du"],one["dv"])==(body["du"],body["dv"]):
        return True
    x0,y0,x1,y1=one["box"]
    if not (x0-8<=body["x"]<=x1+8 and y0-8<=body["y"]<=y1+16):
        return False
    sig=np.asarray(body.get("sig",()),dtype=np.int16).reshape(-1,3)
    return sum(np.abs(GRAYS-color).max(1).min()<=2 for color in sig)>=2


def hidden(frame):
    """Which pixels of the picture it is drawn over."""
    over=np.zeros((608,960),bool)
    for one in find(frame):
        high,wide=one["shape"].shape
        over[one["top"]:one["top"]+high,one["left"]:one["left"]+wide]|=ndimage.binary_closing(one["shape"]>0,iterations=2)
    return over


def covers(frame,tile):
    """Whether it is drawn over a good part of a body on this tile, counted from the battler in the middle, and stands elsewhere."""
    near=[one for one in find(frame) if (one["du"],one["dv"])!=tuple(tile)]
    if not near:
        return False
    x,y=476+32*(tile[0]-tile[1]),241+16*(tile[0]+tile[1])
    return 12<=x<815 and 12<=y<434 and bool(hidden(frame)[y-10:y+11,x-12:x+13].mean()>=.4)


def search(frame,least=.6):
    """Every Onix on the board: [dict(du, dv, left, top, shape, seen)], its tile counted from the middle of the picture.

    A part may be covered by one of ours in front of it or by an attack. All of its edges are tried, so one corner of the
    picture is enough to lay the known shape over it, and then most of its pixels must have the right gray."""
    board=grays(frame)
    if np.count_nonzero(board)<1200:
        return []
    found=[]
    lab,_=ndimage.label(ndimage.binary_dilation(board>0,iterations=2))
    for number,cut in enumerate(ndimage.find_objects(lab),1):
        y,x=np.nonzero((lab[cut]==number)&(board[cut]>0))
        if len(y)<1000:
            continue
        x0,x1,y0,y1=x.min()+cut[1].start,x.max()+cut[1].start,y.min()+cut[0].start,y.max()+cut[0].start
        best=None
        for picture,left,top in shapes():
            high,wide=picture.shape
            body=picture>0
            for at_x in (x0,x1-wide+1):
                for at_y in (y0,y1-high+1):
                    if at_x<0 or at_y<0 or at_x+wide>board.shape[1] or at_y+high>board.shape[0]:
                        continue
                    seen=float((board[at_y:at_y+high,at_x:at_x+wide]==picture)[body].mean())
                    if seen>=least and (best is None or seen>best["seen"]):
                        across,down=(at_x-left-480)/32,(at_y-top-256)/16
                        best=dict(du=round((across+down)/2),dv=round((down-across)/2),off=max(abs(across-round(across)),abs(down-round(down))),
                                  left=at_x,top=at_y,shape=picture,seen=seen)
        if best:
            found.append(best)
    return found
