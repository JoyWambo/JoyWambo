#!/usr/bin/env python3
"""Render JoyWambo's animated GitHub profile cards.

The output is self-contained SVG: no scripts, external fonts, or external images.
Set STATIC=1 to render final animation frames for screenshots and previews.
"""
from __future__ import annotations

import base64, html, json, math, os, random, re, sys, urllib.error, urllib.parse, urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from PIL import Image
from fontTools.ttLib import TTFont
from fontTools.subset import Options, Subsetter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "profile" / "cards"
ICONS_FILE = ROOT / "profile" / "icons.json"
USER = os.getenv("GITHUB_USERNAME", "JoyWambo")
TOKEN = os.getenv("GITHUB_TOKEN", "")
STATIC = os.getenv("STATIC", "0") == "1"
AVATAR = f"https://avatars.githubusercontent.com/u/214700478?v=4"
BG, BORDER, FG, MUTED = "#0F1012", "#26292E", "#F3EEE6", "#A29C94"
ORANGE, BUTTER, SAGE, BLUSH = "#FF8A3D", "#FFD45C", "#8FD694", "#FF9EB1"
HEAT = ["#1C1E22", "#2E4429", "#4C7A38", "#8FD694", "#FFD45C", "#FF8A3D"]
FONT_URLS = {
    "grotesk500": "https://cdn.jsdelivr.net/npm/@fontsource/bricolage-grotesque@5.2.6/files/bricolage-grotesque-latin-500-normal.woff2",
    "grotesk700": "https://cdn.jsdelivr.net/npm/@fontsource/bricolage-grotesque@5.2.6/files/bricolage-grotesque-latin-700-normal.woff2",
    "grotesk800": "https://cdn.jsdelivr.net/npm/@fontsource/bricolage-grotesque@5.2.6/files/bricolage-grotesque-latin-800-normal.woff2",
    "mono": "https://cdn.jsdelivr.net/npm/@fontsource/fragment-mono@5.2.6/files/fragment-mono-latin-400-normal.woff2",
}
FONT_CACHE: dict[str, bytes] = {}
FONT_TT: dict[str, TTFont] = {}

def fallback_avatar_svg()->str:
    return '''<svg xmlns="http://www.w3.org/2000/svg" width="320" height="320" viewBox="0 0 320 320" role="img" aria-label="JW pink gradient avatar">
<defs><radialGradient id="pink" cx="32%" cy="22%" r="88%"><stop stop-color="#FFFFFF"/><stop offset=".44" stop-color="#FCE8EF"/><stop offset="1" stop-color="#E889AD"/></radialGradient><linearGradient id="rim" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#FFFFFF"/><stop offset=".52" stop-color="#FF9EB1"/><stop offset="1" stop-color="#FF8A3D"/></linearGradient><filter id="soft"><feGaussianBlur stdDeviation="12"/></filter></defs>
<circle cx="160" cy="160" r="154" fill="#F5B8CD" opacity=".35" filter="url(#soft)"/><circle cx="160" cy="160" r="150" fill="url(#pink)" stroke="url(#rim)" stroke-width="8"/><circle cx="160" cy="160" r="128" fill="none" stroke="#FFFFFF" stroke-opacity=".7" stroke-width="2"/><path d="M65 110c28-37 64-55 109-56" fill="none" stroke="#FFFFFF" stroke-width="10" stroke-linecap="round" opacity=".66"/><text x="160" y="192" text-anchor="middle" fill="#71394F" font-family="Arial,sans-serif" font-size="98" font-weight="800" letter-spacing="-8">JW</text></svg>'''

def req(url: str, token: str = "", timeout: int = 25) -> bytes:
    headers = {"User-Agent": "JoyWambo-profile-cards/1.0"}
    if token: headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
        return r.read()

def graphql(query: str) -> dict:
    if not TOKEN: raise RuntimeError("GITHUB_TOKEN is not set")
    body = json.dumps({"query": query}).encode()
    data = json.loads(req("https://api.github.com/graphql", TOKEN)) if False else None
    request = urllib.request.Request("https://api.github.com/graphql", data=body,
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json", "User-Agent": "JoyWambo-profile-cards/1.0"})
    with urllib.request.urlopen(request, timeout=30) as r: data = json.loads(r.read())
    if data.get("errors"): raise RuntimeError(str(data["errors"]))
    return data["data"]["user"]

def sample_data() -> dict:
    today = date.today()
    days = []
    rng = random.Random(2147)
    for i in range(371):
        d = today - timedelta(days=370-i)
        n = (rng.choices([0,1,2,3,4,5], [70,14,8,5,2,1])[0] if i % 17 not in (0,1) else 0)
        days.append({"date": d.isoformat(), "count": n})
    return {"name":"Joyce Wambui", "bio":"Software Engineer | Full-Stack Web Developer",
        "avatar":"https://avatars.githubusercontent.com/u/214700478?v=4", "createdAt":"2022-03-01T00:00:00Z",
        "followers":0,"repos":44,"stars":0,"commits":0,"prs":0,"issues":0,"contributed":[],
        "languages":{"TypeScript":42,"JavaScript":25,"HTML":15,"CSS":12,"Python":6},
        "days":days,"total":105,"currentStreak":0,"longestStreak":0,"sample":True,
        "reposList":[{"name":"Taskly","description":"A focused task management app for organizing everyday work.","language":"JavaScript","tech":["JavaScript"],"url":"https://github.com/JoyWambo/Taskly","stars":0},
            {"name":"proshop","description":"An e-commerce application built around a clean shopping experience.","language":"JavaScript","tech":["JavaScript"],"url":"https://github.com/JoyWambo/proshop","stars":0},
            {"name":"userlist-app","description":"A simple user directory for browsing and managing people.","language":"JavaScript","tech":["JavaScript"],"url":"https://github.com/JoyWambo/userlist-app","stars":0},
            {"name":"interactive-gallery","description":"A responsive gallery experience with interactive browsing.","language":"JavaScript","tech":["JavaScript"],"url":"https://github.com/JoyWambo/interactive-gallery","stars":0}],
        "achievements":[{"name":"Pull Shark","tier":"default"}]}

def load_data() -> dict:
    try:
        from_day=(date.today()-timedelta(days=364)).isoformat(); to_day=(date.today()+timedelta(days=1)).isoformat()
        weeks = f'''contributionsCollection(from: "{from_day}T00:00:00Z", to: "{to_day}T00:00:00Z") {{ contributionCalendar {{ totalContributions weeks {{ contributionDays {{ date contributionCount color }} }} }} totalCommitContributions totalPullRequestContributions totalIssueContributions }} repositoriesContributedTo(first:100, includeUserRepositories:false) {{ nodes {{ name owner {{ login }} url }} }}'''
        u = graphql(f'''{{ user(login:"{USER}") {{ name bio avatarUrl createdAt followers {{ totalCount }} repositories(ownerAffiliations:OWNER, first:100, isFork:false) {{ totalCount nodes {{ name description url stargazerCount primaryLanguage {{ name color }} languages(first:10) {{ edges {{ size node {{ name }} }} }} }} }} {weeks} }} }}''')
        cc=u["contributionsCollection"]; cal=cc["contributionCalendar"]
        days=[{"date":x["date"],"count":x["contributionCount"]} for w in cal["weeks"] for x in w["contributionDays"]]
        repos=u["repositories"]["nodes"]
        lang=Counter()
        for r in repos:
            for e in r.get("languages",{}).get("edges",[]): lang[e["node"]["name"]]+=e["size"]
        repos_list=sorted(repos,key=lambda x:x.get("stargazerCount",0),reverse=True)
        d={"name":u.get("name") or USER,"bio":u.get("bio") or "Software Engineer | Full-Stack Web Developer","avatar":u.get("avatarUrl") or AVATAR,
            "createdAt":u["createdAt"],"followers":u["followers"]["totalCount"],"repos":u["repositories"]["totalCount"],
            "stars":sum(x.get("stargazerCount",0) for x in repos),"commits":cc["totalCommitContributions"],"prs":cc["totalPullRequestContributions"],"issues":cc["totalIssueContributions"],
            "contributed":[x["owner"]["login"]+"/"+x["name"] for x in u.get("repositoriesContributedTo",{}).get("nodes",[])],"languages":dict(lang),"days":days,"total":cal["totalContributions"],"currentStreak":0,"longestStreak":0,"sample":False,
            "reposList":[{"name":x["name"],"description":x.get("description") or "A project from my GitHub portfolio.","language":(x.get("primaryLanguage") or {}).get("name") or "Code","tech":[e["node"]["name"] for e in x.get("languages",{}).get("edges",[])[:3]],"url":x["url"],"stars":x.get("stargazerCount",0)} for x in repos_list]}
        # Include real achievements when GitHub's public achievement page can be fetched.
        try:
            page=req(f"https://github.com/{USER}?tab=achievements").decode("utf-8","ignore")
            names=[]
            for n in re.findall(r'aria-label="Achievement: ([^"]+)"',page):
                if n not in names:names.append(n)
            d["achievements"]=[]
            for n in names:
                d["achievements"].append({"name":n,"tier":"default"})
        except Exception: d["achievements"]=[]
        return derive_streaks(d)
    except Exception as exc:
        print(f"Live GitHub data unavailable; using clearly labeled sample values: {exc}", file=sys.stderr)
        return derive_streaks(sample_data())

def derive_streaks(d:dict)->dict:
    best=run=0; cur=0; best_range=("—","—"); run_start=None
    for item in d["days"]:
        if item["count"]:
            if run==0:run_start=item["date"]
            run+=1
            if run>best:best=run;best_range=(run_start,item["date"])
        else:run=0
    current_end="—";current_start="—"
    recent=d["days"]
    if recent and recent[-1]["date"]==date.today().isoformat() and recent[-1]["count"]==0: recent=recent[:-1]
    for item in reversed(recent):
        if item["count"]:
            cur+=1;current_end=item["date"];current_start=item["date"]
        else:break
    d["currentStreak"]=cur; d["longestStreak"]=best
    d["currentRange"]=(current_start,current_end);d["longestRange"]=best_range
    contributions=d.get("total",0)
    d["rank"]="S" if contributions>=1200 else "A+" if contributions>=650 else "A" if contributions>=350 else "A-" if contributions>=180 else "B+" if contributions>=60 else "B"
    return d

def ensure_icons(names:list[str])->dict:
    try: data=json.loads(ICONS_FILE.read_text())
    except Exception: data={}
    slugmap={"GitHub":"github","TypeScript":"typescript","JavaScript":"javascript","React":"react","Node.js":"nodedotjs","Python":"python","MongoDB":"mongodb","PostgreSQL":"postgresql","Tailwind CSS":"tailwindcss","Next.js":"nextdotjs","Vite":"vite","Figma":"figma","Docker":"docker","Azure":"microsoftazure","Git":"git","HTML":"html5","CSS":"css3","Express":"express","Redux":"redux","Sass":"sass","Supabase":"supabase","MySQL":"mysql","LeetCode":"leetcode","CodeChef":"codechef","GeeksforGeeks":"geeksforgeeks","HackerRank":"hackerrank","LinkedIn":"linkedin","Email":"gmail","GitHub Actions":"githubactions","Expo":"expo","Firebase":"firebase","TanStack":"tanstack","shadcn/ui":"shadcnui","Linux":"linux","Heroku":"heroku","Render":"render"}
    brand_colors={"GitHub":"333333","TypeScript":"24598D","JavaScript":"846A00","React":"226E78","Node.js":"317137","Python":"235A7E","MongoDB":"317137","PostgreSQL":"385879","Tailwind CSS":"176B78","Next.js":"252525","Vite":"A26816","Figma":"A84A32","Docker":"26699C","Azure":"28608C","Git":"A63B26","HTML":"A84626","CSS":"315F91","Express":"343434","Redux":"6E465B","Sass":"995476","Supabase":"287654","MySQL":"375F80","LeetCode":"A4741C","CodeChef":"8B4934","GeeksforGeeks":"287044","HackerRank":"26705A","LinkedIn":"285984","Email":"8C493A","GitHub Actions":"2E6192","Expo":"4E5667","Firebase":"8D6610","TanStack":"805C28","shadcn/ui":"333333","Linux":"957314","Heroku":"614F69","Render":"333333","Vite":"A26816"}
    def fetch_icon(name):
        if name in data and data[name].get("path"): return name, None
        slug=slugmap.get(name,re.sub(r"[^a-z0-9]", "", name.lower()))
        try:
            svg=req(f"https://cdn.jsdelivr.net/npm/simple-icons@v15/icons/{slug}.svg",timeout=8).decode()
            m=re.search(r'<path[^>]*d="([^"]+)"',svg)
            color=re.search(r'fill="?#?([0-9A-Fa-f]{6})"?',svg)
            if m: return name,{"path":html.unescape(m.group(1)),"color":(color.group(1).upper() if color else "F3EEE6"),"viewBox":"0 0 24 24"}
        except Exception: pass
        return name, None
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures=[pool.submit(fetch_icon,n) for n in names]
        for f in as_completed(futures):
            name,record=f.result()
            if record: data[name]=record
    for name in names:
        if name in data: data[name]["color"]=brand_colors.get(name,data[name].get("color","F3EEE6"))
    ICONS_FILE.parent.mkdir(parents=True,exist_ok=True)
    ICONS_FILE.write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n")
    return data

def font_bytes(role:str)->bytes:
    if role not in FONT_CACHE:
        FONT_CACHE[role]=req(FONT_URLS[role],timeout=25)
        FONT_TT[role]=TTFont(__import__('io').BytesIO(FONT_CACHE[role]))
    return FONT_CACHE[role]

def subset_font(role:str, chars:str)->str:
    try:
        src=TTFont(__import__('io').BytesIO(font_bytes(role)))
        opts=Options(); opts.flavor="woff"; opts.layout_features="*"; opts.name_IDs=[0,1,2,3,4,5,6]; opts.name_languages=[0x409]
        sub=Subsetter(options=opts); sub.populate(text=chars); sub.subset(src)
        out=__import__('io').BytesIO(); src.flavor="woff"; src.save(out)
        return "data:font/woff;base64,"+base64.b64encode(out.getvalue()).decode()
    except Exception as e:
        print(f"Font subset fallback for {role}: {e}",file=sys.stderr); return ""

def text_width(role:str,text:str,size:float)->float:
    try:
        f=FONT_TT.get(role) or TTFont(__import__('io').BytesIO(font_bytes(role)))
        cmap=f.getBestCmap(); metrics=f["hmtx"].metrics; upm=f["head"].unitsPerEm
        units=sum(metrics.get(cmap.get(ord(c),".notdef"),(upm//2,0))[0] for c in text)
        return units/upm*size
    except Exception: return len(text)*size*.54

def esc(s)->str:return html.escape(str(s),quote=True)
def text(x,y,s,size=16,fill=FG,family="mono",weight=400,anchor="start",extra=""):
    role={"mono":"mono","g500":"grotesk500","g700":"grotesk700","g800":"grotesk800"}.get(family,"mono")
    fontface={"mono":"Fragment","g500":"Grotesk500","g700":"Grotesk700","g800":"Grotesk800"}.get(family,family)
    measured=text_width(role,str(s),size)
    return f'<text x="{x}" y="{y}" fill="{fill}" font-size="{size}" font-family="{fontface}" font-weight="{weight}" text-anchor="{anchor}" textLength="{measured:.2f}" lengthAdjust="spacingAndGlyphs" {extra}>{esc(s)}</text>'

def card_open(w,h,title=None):
    title_svg=f'<text x="36" y="43" class="eyebrow">{esc(title)}</text>' if title else ""
    static_css = '.static *{animation:none!important;transition:none!important}.static .avatar-photo{opacity:1!important}.static .tile{opacity:0!important;transform:translate(0,0)!important}.static .grid-cell{transform:none!important}' if STATIC else ''
    reduced_css = '.avatar-photo{opacity:1!important}.tile{opacity:0!important;transform:translate(0,0)!important}.grid-cell{transform:none!important}'
    return f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{esc(title or 'JoyWambo profile card')}" class="{'static' if STATIC else ''}"><defs>
    <linearGradient id="ring"><stop stop-color="{ORANGE}"/><stop offset=".48" stop-color="{BUTTER}"/><stop offset="1" stop-color="{SAGE}"/></linearGradient>
    <linearGradient id="shine"><stop stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff" stop-opacity=".6"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
    <linearGradient id="face" x2="0" y2="1"><stop stop-color="{BUTTER}"/><stop offset="1" stop-color="{ORANGE}"/></linearGradient>
    <radialGradient id="ball"><stop offset="0" stop-color="#fff"/><stop offset=".65" stop-color="#E0D8CB"/><stop offset=".9" stop-color="#B7AD9E"/><stop offset="1" stop-color="#5E574E"/></radialGradient>
    <filter id="shadow" x="-40%" y="-40%" width="180%" height="180%"><feGaussianBlur stdDeviation="5"/></filter>
    <style><![CDATA[@font-face{{font-family:Grotesk500;src:url('{subset_font('grotesk500',FG+MUTED+ORANGE+BUTTER+SAGE+BLUSH+'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 ~/.:—-·@+!%') }')}}
    @font-face{{font-family:Grotesk700;src:url('{subset_font('grotesk700',FG+MUTED+ORANGE+BUTTER+SAGE+BLUSH+'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 ~/.:—-·@+!%') }')}}
    @font-face{{font-family:Grotesk800;src:url('{subset_font('grotesk800',FG+MUTED+ORANGE+BUTTER+SAGE+BLUSH+'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 ~/.:—-·@+!%') }')}}
    @font-face{{font-family:Fragment;src:url('{subset_font('mono',FG+MUTED+ORANGE+BUTTER+SAGE+BLUSH+'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 ~/.:—-·@+!%') }')}}
    *{{box-sizing:border-box}}.bg{{fill:{BG};stroke:{BORDER};stroke-width:1}}.eyebrow{{font:12px Fragment,monospace;fill:{MUTED};letter-spacing:1.2px}}.muted{{fill:{MUTED}}}.mono{{font-family:Fragment,monospace}}.g500{{font-family:Grotesk500,sans-serif}}.g700{{font-family:Grotesk700,sans-serif}}.g800{{font-family:Grotesk800,sans-serif}}{static_css}
    @keyframes drift{{50%{{transform:translateY(-5px)}}}}@keyframes spin{{to{{transform:rotate(360deg)}}}}@keyframes shimmer{{0%{{transform:translateX(-180px)}}100%{{transform:translateX(1300px)}}}}@keyframes pulse{{50%{{opacity:.42}}}}@keyframes type{{0%,20%{{width:0}}70%,100%{{width:100%}}}}@keyframes blink{{50%{{opacity:0}}}}@keyframes appear{{0%{{opacity:0;transform:translateY(-12px)}}75%{{transform:translateY(2px)}}100%{{opacity:1;transform:translateY(0)}}}}
    @media(prefers-reduced-motion:reduce){{*,*::before,*::after{{animation:none!important;transition:none!important}}svg animate,svg animateMotion{{display:none!important}}{reduced_css}}}
    ]]></style></defs><rect class="bg" x=".5" y=".5" width="{w-1}" height="{h-1}" rx="18"/>{title_svg}'''

def icon(name:str,x:float,y:float,size:float,icons:dict,color=None):
    rec=icons.get(name,{})
    c=color or ("#"+rec.get("color","F3EEE6"))
    if rec.get("path"):
        return f'<svg x="{x-size/2}" y="{y-size/2}" width="{size}" height="{size}" viewBox="{rec.get("viewBox","0 0 24 24")}"><path d="{esc(rec["path"])}" fill="{c}"/></svg>'
    return f'<circle cx="{x}" cy="{y}" r="{size/2+3}" fill="{BG}" stroke="{c}"/><text x="{x}" y="{y+size*.24}" text-anchor="middle" font-family="Fragment" font-size="{size*.65}" fill="{c}">{esc(name[:1])}</text>'

def svg_header(d,icons):
    w,h=1280,292; s=[card_open(w,h)]
    s.append('<defs><clipPath id="avatar"><circle cx="171" cy="145" r="71"/></clipPath><mask id="fade"><rect x="0" y="0" width="1280" height="292" fill="white"/></mask></defs>')
    s.append('<circle cx="171" cy="145" r="89" fill="none" stroke="url(#ring)" stroke-width="2" stroke-dasharray="12 8" style="transform-origin:171px 145px;animation:spin 18s linear infinite"/>')
    counts=[x["count"] for x in d["days"][-364:]]
    weekly=[sum(counts[i:i+7]) for i in range(0,len(counts),7)][:52]
    for i in range(52):
        a=(i*360/52)-90; rad=math.radians(a); n=weekly[i] if i<len(weekly) else 0; heat=min(5,int(n/3))
        x1=171+math.cos(rad)*96;y1=145+math.sin(rad)*96;x2=171+math.cos(rad)*(102+min(8,n));y2=145+math.sin(rad)*(102+min(8,n))
        s.append(f'<path d="M{x1:.1f} {y1:.1f}L{x2:.1f} {y2:.1f}" stroke="{HEAT[heat]}" stroke-width="2.4" stroke-linecap="round"/>')
    # Real photo assembles via 450 sampled-color tiles. Each tile's offsets are fixed and reduced motion preserves the final image.
    avatar_path=OUT/"avatar.jpg"; photo=None; avatar_bytes=b""
    try:
        avatar_bytes=req(d["avatar"])
        photo=Image.open(__import__('io').BytesIO(avatar_bytes)).convert("RGB").resize((30,15))
    except Exception: pass
    s.append('<g clip-path="url(#avatar)">')
    if photo:
        for yy in range(15):
            for xx in range(30):
                col=photo.getpixel((xx,yy)); color="#%02x%02x%02x"%col; idx=yy*30+xx
                dx=((idx*37)%261)-130;dy=((idx*61)%201)-100;rot=((idx*13)%100)-50
                delay=(idx%48)*.018
                s.append(f'<rect class="tile" x="{100+xx*4.8:.1f}" y="{109+yy*4.8:.1f}" width="5" height="5" fill="{color}" style="transform:translate({dx}px,{dy}px) rotate({rot}deg);transform-box:fill-box;transform-origin:center;animation:tile{idx%2} 14s {delay:.2f}s infinite"/>')
        photo_uri="data:image/jpeg;base64,"+base64.b64encode(avatar_bytes).decode()
        s.append(f'<image class="avatar-photo" href="{photo_uri}" x="100" y="74" width="142" height="142" preserveAspectRatio="xMidYMid slice" opacity="0" style="animation:photo 14s 1.3s infinite"/>')
    else:
        fallback_uri="data:image/svg+xml;base64,"+base64.b64encode(fallback_avatar_svg().encode()).decode()
        s.append(f'<image href="{fallback_uri}" x="100" y="74" width="142" height="142" preserveAspectRatio="xMidYMid meet"/>')
    s.append('<rect x="98" y="70" width="150" height="150" fill="url(#shine)" opacity="0" style="animation:sweep 14s 2s infinite"/><style><![CDATA[@keyframes photo{0%,8%{opacity:0}14%,82%{opacity:1}90%,100%{opacity:0}}@keyframes tile0{0%,80%,100%{opacity:0}4%,78%{opacity:1;transform:translate(0,0) rotate(0)}}@keyframes tile1{0%,79%,100%{opacity:0}5%,78%{opacity:1;transform:translate(0,0) rotate(0)}}@keyframes sweep{0%,12%{opacity:0;transform:translateX(-170px)}20%{opacity:.7}30%,100%{opacity:0;transform:translateX(170px)}}]]></style></g>')
    s.append('<circle cx="228" cy="198" r="9" fill="#0F1012"/><circle cx="228" cy="198" r="5.5" fill="#8FD694"/><circle cx="171" cy="145" r="71" fill="none" stroke="#F3EEE6" stroke-opacity=".18"/>')
    s.append('<circle cx="171" cy="145" r="116" fill="none" stroke="#A29C94" stroke-opacity=".18" stroke-dasharray="2 8"/>')
    orbital=["React","TypeScript","Node.js","Python","Git","Docker","PostgreSQL","Next.js"]
    for i,n in enumerate(orbital):
        a=2*math.pi*i/len(orbital)-math.pi/2;x=171+math.cos(a)*116;y=145+math.sin(a)*116
        s.append(f'<g style="transform-origin:171px 145px;animation:spin 26s linear infinite">{icon(n,x,y,15,icons)}</g>')
    s += [text(330,53,"~/github $ whoami",14,SAGE,"mono"),text(326,130,d["name"],70,FG,"g800",800),
          '<g><text x="332" y="166" font-family="Fragment" font-size="16" fill="#FF8A3D">Software Engineer<animate attributeName="opacity" values="1;0;0;0;1" keyTimes="0;.23;.25;.73;1" dur="12s" repeatCount="indefinite"/></text><text x="332" y="166" font-family="Fragment" font-size="16" fill="#FF8A3D" opacity="0">Full-Stack Developer<animate attributeName="opacity" values="0;1;0;0" keyTimes="0;.25;.48;1" dur="12s" repeatCount="indefinite"/></text><text x="332" y="166" font-family="Fragment" font-size="16" fill="#FF8A3D" opacity="0">Frontend Engineer<animate attributeName="opacity" values="0;1;0;0" keyTimes="0;.5;.73;1" dur="12s" repeatCount="indefinite"/></text><text x="332" y="166" font-family="Fragment" font-size="16" fill="#FF8A3D" opacity="0">Product-minded Builder<animate attributeName="opacity" values="0;1;0;0" keyTimes="0;.75;.98;1" dur="12s" repeatCount="indefinite"/></text><rect x="556" y="150" width="8" height="20" fill="#FF8A3D" style="animation:blink 1s step-end infinite"/></g>',
          text(332,200,"Nairobi, Kenya  ·  Full-stack web developer",15,MUTED,"g500"),
          text(332,226,"Education: college and study years not listed publicly",13,MUTED,"mono"),
          text(332,247,"Learning: cloud deployment, Azure & scalable systems",13,FG,"mono"),
          text(332,273,f"{d['followers']} followers  ·  {d['stars']} stars  ·  {d['repos']} repos  ·  {d['total']} contributions",13,MUTED,"mono")]
    if d["sample"]: s.append(text(1210,27,"SAMPLE DATA",10,ORANGE,"mono",anchor="end"))
    s.append('<rect x="1030" y="68" width="205" height="43" rx="21" fill="#191B1E" stroke="#34383D"/><circle cx="1053" cy="90" r="5" fill="#8FD694"/><text x="1067" y="95" class="eyebrow">OPEN TO COLLABORATE</text>')
    return "".join(s)+"</svg>"

def svg_about(d):
    s=[card_open(1280,382,"02 / ABOUT ME"),'<circle cx="70" cy="85" r="21" fill="#282B30"/><text x="70" y="91" text-anchor="middle" font-size="12" fill="#F3EEE6" font-family="Grotesk700">JW</text><circle cx="87" cy="100" r="5" fill="#8FD694"/>',text(105,82,"Joyce Wambui",18,FG,"g700",700),text(105,101,"online · usually replies in a commit",12,SAGE,"mono")]
    lines=[("What do you build?","Full-stack apps, business systems, and useful digital products."),("Where are you based?","Nairobi, Kenya — building for people and real workflows."),("Your day-to-day stack?","React, TypeScript, Node.js, MongoDB, and PostgreSQL."),("What are you learning?","Cloud deployment, Azure, and scalable system design."),("What do you value in software?","Clear interfaces, reliable APIs, and simple experiences."),("What kind of work excites you?","SaaS, e-commerce, dashboards, and thoughtful automation."),("What guides your approach?","Product thinking, creativity, and practical engineering."),("Want to build something together?","Let’s make a useful idea work in the real world.")]
    for i,(q,a) in enumerate(lines):
        y=139+i*29; s.append(f'<g style="animation:appear 22s {i*1.1:.1f}s infinite">')
        s.append(f'<circle cx="45" cy="{y-5}" r="3" fill="{BUTTER}"/><circle cx="59" cy="{y-5}" r="3" fill="{BUTTER}"/><circle cx="73" cy="{y-5}" r="3" fill="{BUTTER}"/>')
        s.append(f'<rect x="30" y="{y}" width="490" height="22" rx="11" fill="#1C1E22"/><text x="46" y="{y+15}" fill="{MUTED}" font-family="Fragment" font-size="12">{esc(q)}</text>')
        s.append(f'<rect x="570" y="{y}" width="680" height="22" rx="11" fill="{ORANGE}"/><text x="588" y="{y+15}" fill="#1B1713" font-family="Grotesk500" font-size="13">{esc(a)}</text></g>')
    return "".join(s)+"</svg>"

def svg_tech(icons):
    s=[card_open(1280,520,"03 / TOOLKIT · 36 TOOLS · THREE ORBITAL RINGS")]
    groups=[("FRONTEND",["React","TypeScript","JavaScript","HTML","CSS","Tailwind CSS","Next.js","Vite","Redux","Sass","shadcn/ui","Figma"],ORANGE),
            ("BACKEND & DATA",["Node.js","Express","MongoDB","PostgreSQL","MySQL","Supabase","Python","Firebase","Git","GitHub Actions","Docker","Linux"],SAGE),
            ("TOOLS & CLOUD",["Azure","Git","GitHub","Docker","Heroku","Render","Figma","TanStack","Expo","JavaScript","TypeScript","React"],BUTTER)]
    for ri,(title,names,col) in enumerate(groups):
        cx=640;cy=165+ri*120;rx=442-ri*44;ry=32+ri*2
        s.append(text(82,cy+4,title,11,col,"mono",anchor="middle"))
        s.append(f'<g style="transform-origin:{cx}px {cy}px;animation:spin {42+ri*6}s linear infinite{" reverse" if ri%2 else ""}">')
        s.append(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="none" stroke="{col}" stroke-opacity=".28" stroke-dasharray="3 8"/>')
        for i,n in enumerate(names):
            a=2*math.pi*i/12; x=cx+math.cos(a)*rx;y=cy+math.sin(a)*ry
            # Glossy cream balls and brand-coloured path logos. Orbital items are deliberately subtle at the back.
            size=28; op=.55+.45*((math.sin(a)+1)/2)
            s.append(f'<g opacity="{op:.2f}" style="transform-origin:{x:.1f}px {y:.1f}px;animation:drift {4+(i%4)}s {i*.12:.1f}s ease-in-out infinite"><ellipse cx="{x:.1f}" cy="{y+19:.1f}" rx="19" ry="4" fill="#000" opacity=".55" filter="url(#shadow)"/><circle cx="{x:.1f}" cy="{y:.1f}" r="19" fill="url(#ball)" stroke="#fff" stroke-opacity=".28"/><ellipse cx="{x-6:.1f}" cy="{y-8:.1f}" rx="6" ry="3" fill="#fff" opacity=".7"/>{icon(n,x,y,size,icons)}</g>')
        s.append('</g>')
    s.append(text(640,500,"Built with care · tuned for the details",13,MUTED,"mono",anchor="middle"))
    return "".join(s)+"</svg>"

def svg_stats(d):
    s=[card_open(630,308,"04A / GITHUB STATS"),'<line x1="42" y1="252" x2="360" y2="252" stroke="#383B40"/>']
    vals=[("COMMITS",d["commits"],ORANGE),("PULL REQUESTS",d["prs"],SAGE),("ISSUES",d["issues"],BUTTER),("STARS",d["stars"],BLUSH)]
    for i,(lab,val,col) in enumerate(vals):
        x=65+i*72; height=35+int(68*math.log1p(val)/math.log1p(max([v for _,v,_ in vals]+[1])))
        s.append(f'<polygon points="{x},{252-height} {x+25},{242-height} {x+49},{252-height} {x+25},{262-height}" fill="{col}" opacity=".86"/><polygon points="{x+25},{252-height} {x+49},{242-height} {x+49},252 {x+25},262" fill="#A95024"/><rect x="{x+25}" y="{252-height}" width="24" height="{height}" fill="url(#face)" opacity=".7"/>')
        s.append(text(x+25,236-height,str(val),13,FG,"mono",anchor="middle"));s.append(text(x+25,278,lab,9,MUTED,"mono",anchor="middle"))
    s.append('<g style="transform-origin:514px 153px;animation:coin 6s ease-in-out infinite"><circle cx="514" cy="153" r="62" fill="#6C5018" stroke="#FFD45C" stroke-width="2"/>')
    s.append(f'<circle cx="514" cy="153" r="50" fill="none" stroke="#FFE9A3" stroke-opacity=".5" stroke-width="2"/><text x="514" y="170" text-anchor="middle" fill="#FFF0B4" font-family="Grotesk800" font-weight="800" font-size="40">{d.get("rank","B")}</text></g><style><![CDATA[@keyframes coin{{50%{{transform:rotateY(180deg)}}}}]]></style>')
    if d["sample"]: s.append(text(600,25,"SAMPLE",9,ORANGE,"mono",anchor="end"))
    return "".join(s)+"</svg>"

def svg_lang(d):
    langs=sorted(d["languages"].items(),key=lambda kv:kv[1],reverse=True)[:6] or [("TypeScript",40),("JavaScript",30),("HTML",15),("CSS",10),("Python",5)]
    total=sum(v for _,v in langs) or 1; colors=[ORANGE,BUTTER,SAGE,BLUSH,"#D6C7AA","#878078"]
    s=[card_open(630,308,"04B / MOST USED LANGUAGES")];cx,cy,r=178,165,85; angle=-90
    for i,(name,val) in enumerate(langs):
        pct=val/total; sweep=pct*360; a1=math.radians(angle);a2=math.radians(angle+sweep)
        x1=cx+r*math.cos(a1);y1=cy+r*math.sin(a1);x2=cx+r*math.cos(a2);y2=cy+r*math.sin(a2);large=1 if sweep>180 else 0
        s.append(f'<path d="M{cx} {cy}L{x1:.1f} {y1:.1f}A{r} {r} 0 {large} 1 {x2:.1f} {y2:.1f}Z" fill="{colors[i]}" stroke="#0F1012" stroke-width="2" style="animation:appear 2s {i*.18}s both"/>')
        s.append(f'<path d="M{x1:.1f} {y1+8:.1f}A{r} {r} 0 {large} 1 {x2:.1f} {y2+8:.1f}L{x2:.1f} {y2:.1f}A{r} {r} 0 {large} 0 {x1:.1f} {y1:.1f}Z" fill="#80512F" opacity=".6"/>')
        angle+=sweep
    s.append('<circle cx="178" cy="165" r="48" fill="#0F1012"/><text x="178" y="161" text-anchor="middle" fill="#F3EEE6" font-family="Grotesk700" font-size="14">LANGUAGES</text><text x="178" y="181" text-anchor="middle" fill="#A29C94" font-family="Fragment" font-size="10">BY BYTES</text>')
    for i,(name,val) in enumerate(langs):
        y=103+i*29;s.append(f'<circle cx="340" cy="{y}" r="5" fill="{colors[i]}"/>{text(356,y+4,name,13,FG,"g500")}{text(590,y+4,f"{val/total*100:.1f}%",12,MUTED,"mono",anchor="end")}')
    return "".join(s)+"</svg>"

def svg_streak(d):
    s=[card_open(1280,184,"05 / STREAKS · KEEP SHOWING UP"),'<circle cx="219" cy="112" r="40" fill="none" stroke="#292C31" stroke-width="7"/><circle cx="219" cy="112" r="40" fill="none" stroke="#8FD694" stroke-width="7" stroke-dasharray="180 260" transform="rotate(-90 219 112)"/>']
    s.append('<path d="M215 132c-26-21-7-42 5-56 1 15 12 17 13 30 8-9 11-15 8-24 22 22 14 52-6 56-8 2-15 0-20-6z" fill="#FF8A3D" style="animation:drift 1.2s ease-in-out infinite"/>')
    current_range=d.get("currentRange",("—","—"));longest_range=d.get("longestRange",("—","—"))
    metrics=[("TOTAL CONTRIBUTIONS",d["total"],f"{d['days'][0]['date']} → {d['days'][-1]['date']}",ORANGE),("CURRENT STREAK",f"{d['currentStreak']} days",f"{current_range[0]} → {current_range[1]}",SAGE),("LONGEST STREAK",f"{d['longestStreak']} days",f"{longest_range[0]} → {longest_range[1]}",BUTTER)]
    for i,(lab,val,sub,col) in enumerate(metrics):
        x=390+i*290
        s += [text(x,91,lab,11,MUTED,"mono"),text(x,128,val,30,col,"g800",800),text(x,151,sub,12,MUTED,"mono")]
    if d["sample"]: s.append(text(1237,27,"SAMPLE DATA",9,ORANGE,"mono",anchor="end"))
    return "".join(s)+"</svg>"

def svg_tetris(d):
    days=d["days"][-371:]; start=0; cell=13; gap=4; x0=99;y0=82
    s=[card_open(1280,270,"06 / CONTRIBUTION TETRIS · 53 WEEKS")]
    shown=set()
    for i,item in enumerate(days):
        month=date.fromisoformat(item["date"]).strftime("%b").upper()
        col=i//7
        if month not in shown:
            shown.add(month);s.append(text(x0+col*(cell+gap),y0-14,month,9,MUTED,"mono"))
    for row,name in enumerate(["M","T","W","T","F","S","S"]):s.append(text(67,y0+row*17+10,name,8,MUTED,"mono",anchor="middle"))
    maxc=max([x["count"] for x in days]+[1])
    for col in range(53):
        for row in range(7):
            i=col*7+row
            if i>=len(days):continue
            item=days[i]; n=item["count"]; heat=min(5,int(n/maxc*5.5)) if n else 0
            x=x0+col*(cell+gap);y=y0+row*(cell+gap);delay=(col*.07+row*.012)%8
            is_today=item["date"]==date.today().isoformat()
            anim=' class="grid-cell today"' if STATIC and is_today else ' class="grid-cell"' if STATIC else f' class="grid-cell{ " today" if is_today else "" }" style="transform:translateY(-140px);animation:drop 16s {delay:.2f}s cubic-bezier(.3,.9,.5,1) infinite{",pulse 1.8s ease-in-out infinite" if is_today else ""}"'
            title=esc(f"{item['date']}: {n} contributions")
            s.append(f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="3" fill="{HEAT[heat]}" stroke="#34383D" stroke-width=".5"{anim}><title>{title}</title></rect>')
    s.append('<rect x="94" y="77" width="930" height="119" fill="url(#shine)" opacity=".12" style="animation:shimmer 16s linear infinite"/><line x1="83" y1="65" x2="1200" y2="65" stroke="#6D6A5E" stroke-width="2"/><g style="animation:crane 16s linear infinite"><rect x="96" y="50" width="36" height="14" rx="4" fill="#FFD45C"/><path d="M110 64v12m12-12v12" stroke="#FFD45C" stroke-width="2"/><path d="M109 76q7 8 14 0" fill="none" stroke="#FFD45C" stroke-width="2"/><rect x="115" y="77" width="10" height="10" fill="#FF8A3D"/></g><style><![CDATA[@keyframes drop{0%,3%{transform:translateY(-140px);opacity:0}6%{transform:translateY(9px);opacity:1}7%{transform:translateY(-3px)}8%,82%{transform:translateY(0)}92%,100%{transform:scale(1.3);opacity:0}}@keyframes crane{0%{transform:translateX(0)}80%{transform:translateX(1000px)}100%{transform:translateX(0)}}]]></style>')
    if d["sample"]:s.append(text(1237,27,"SAMPLE DATA",9,ORANGE,"mono",anchor="end"))
    s.append(text(1043,248,"LESS",9,MUTED,"mono"))
    for i,col in enumerate(HEAT):s.append(f'<rect x="1073" y="238" width="11" height="11" rx="2" fill="{col}"/>')
    s.append(text(1155,248,"MORE",9,MUTED,"mono"))
    return "".join(s)+"</svg>"

def svg_activity(d):
    last=d["days"][-60:];s=[card_open(1280,228,"07 / CONTRIBUTION ACTIVITY · LAST 60 DAYS")]
    vals=[x["count"] for x in last] or [0]*60;maxv=max(vals+[1]);pts=[]
    for i,v in enumerate(vals):pts.append((110+i*17,172-(v/maxv)*85))
    for y in (90,130,170):s.append(f'<path d="M100 {y}H1190" stroke="#303238" stroke-dasharray="3 7"/>')
    path="M"+" L".join(f"{x:.1f} {y:.1f}" for x,y in pts)
    s.append(f'<path d="{path} L{pts[-1][0]} 182 L{pts[0][0]} 182Z" fill="url(#face)" opacity=".28"/><path d="{path}" fill="none" stroke="{ORANGE}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>')
    peak=max(range(len(vals)),key=vals.__getitem__);px,py=pts[peak]
    s.append(f'<circle cx="{px}" cy="{py}" r="6" fill="{BUTTER}"/><rect x="{px-51}" y="{py-35}" width="102" height="24" rx="8" fill="#25272C" stroke="#6A4A31"/><text x="{px}" y="{py-19}" text-anchor="middle" fill="#FFD45C" font-family="Fragment" font-size="10">PEAK · {vals[peak]} CONTRIBUTIONS</text>')
    s.append(f'<circle cx="{pts[0][0]}" cy="{pts[0][1]}" r="5" fill="#F3EEE6" stroke="{ORANGE}" stroke-width="3"><animateMotion dur="8s" repeatCount="indefinite" path="{path[1:]}"/></circle>')
    if d["sample"]: s.append(text(1215,25,"SAMPLE DATA",9,ORANGE,"mono",anchor="end"))
    return "".join(s)+"</svg>"

def svg_trophies(d):
    rows=[("COMMITS",d["commits"],500,ORANGE),("STARS",d["stars"],100,BUTTER),("PULL REQUESTS",d["prs"],100,SAGE),("REPOSITORIES",d["repos"],50,BLUSH),("FOLLOWERS",d["followers"],250,BUTTER),("ISSUES",d["issues"],100,SAGE),("YEARS",max(0,(date.today()-date.fromisoformat(d["createdAt"][:10])).days//365),5,ORANGE)]
    s=[card_open(1280,275,"08 / TROPHY CABINET · EARNED, NOT GIVEN")]
    for i,(label,value,goal,col) in enumerate(rows):
        cx=99+i*180; tier="S" if value>=goal else "A+" if value>=goal*.8 else "A" if value>=goal*.6 else "A-" if value>=goal*.4 else "B+" if value>=goal*.2 else "B"
        s.append(f'<ellipse cx="{cx}" cy="217" rx="48" ry="10" fill="#191A1D" stroke="#33363B"/><path d="M{cx-35} 205h70l-10 15h-50z" fill="url(#ball)"/><path d="M{cx-20} 199h40v10h-40z" fill="#74602B"/><path d="M{cx-14} 129h28v30h-28z" fill="url(#ring)"/><path d="M{cx-28} 122h18v10h-15q-10 23 12 20v9q-30 0-27-27zM{cx+28} 122h-18v10h15q10 23-12 20v9q30 0 27-27z" fill="url(#ring)"/><circle cx="{cx}" cy="127" r="22" fill="url(#ring)" stroke="#FFE8A0"/><text x="{cx}" y="133" fill="#241B0C" text-anchor="middle" font-family="Grotesk800" font-size="16">{tier}</text>')
        s.append(text(cx,178,str(value),17,FG,"g700",700,anchor="middle"));s.append(text(cx,195,label,9,MUTED,"mono",anchor="middle"))
        pct=min(100,int(value/goal*100)) if goal else 0;s.append(f'<rect x="{cx-38}" y="237" width="76" height="4" rx="2" fill="#292B30"/><rect x="{cx-38}" y="237" width="{76*pct/100:.1f}" height="4" rx="2" fill="{col}"/>')
    if d["sample"]:s.append(text(1237,25,"SAMPLE DATA",9,ORANGE,"mono",anchor="end"))
    return "".join(s)+"</svg>"

def svg_achievements(d):
    ach=d.get("achievements") or [{"name":"Pull Shark","tier":"default"}]
    s=[card_open(1280,195,"09 / ACHIEVEMENTS · A LITTLE PROOF OF PRACTICE")]
    if d["sample"]: s.append(text(1237,25,"SAMPLE DATA",9,ORANGE,"mono",anchor="end"))
    for i,item in enumerate(ach[:8]):
        x=100+i*155;y=111;name=item["name"];color=[ORANGE,BUTTER,SAGE,BLUSH][i%4]
        points=" ".join(f"{x+42+36*math.cos(math.radians(a)):.1f},{y+36*math.sin(math.radians(a)):.1f}" for a in range(0,360,60))
        s.append(f'<polygon points="{points}" fill="#212328" stroke="{color}" stroke-width="2"/><polygon points="{points}" fill="none" stroke="{color}" stroke-opacity=".28" stroke-width="8"/>')
        # Original drawn glyphs: stylized shark fin, rising bars, and star marks.
        s.append(f'<path d="M{x+22} {y+9}q15 5 23 23q-12-5-25-2q4-11 2-21zm5 27l22-9" fill="{color}"/>')
        tier=item.get("tier","default").upper();tier_label=tier if tier in {"X2","X3","GOLD","SILVER","BRONZE"} else "BASE"
        s.append(text(x+42,162,name,10,FG,"mono",anchor="middle"));s.append(f'<g style="transform-origin:{x+74}px {y-15}px;animation:spin 8s {i*.4}s ease-in-out infinite"><rect x="{x+52}" y="{y-54}" width="42" height="18" rx="9" fill="{color}"/><text x="{x+73}" y="{y-41}" fill="#171513" font-family="Fragment" font-size="8" text-anchor="middle">{tier_label}</text></g>')
    return "".join(s)+"</svg>"

def svg_competitive():
    plat=[("LeetCode","LEETCODE",ORANGE,"leetcode.com/"),("CodeChef","CODECHEF",BLUSH,"codechef.com/users/"),("GeeksforGeeks","GEEKSFORGEEKS",SAGE,"geeksforgeeks.org/user/"),("HackerRank","HACKERRANK",BUTTER,"hackerrank.com/")]
    s=[card_open(1280,184,"10 / COMPETITIVE PROGRAMMING · COUNTS TO PERSONALIZE")]
    for i,(name,brand,col,url) in enumerate(plat):
        x=35+i*305
        s.append(f'<a href="https://{url}" target="_blank"><rect x="{x}" y="62" width="286" height="94" rx="16" fill="{col}"/><text x="{x+22}" y="96" fill="#171513" font-family="Grotesk800" font-weight="800" font-size="17">{name}</text><text x="{x+22}" y="119" fill="#171513" opacity=".7" font-family="Fragment" font-size="11">PROFILE LINK · ADD HANDLE / COUNT</text><text x="{x+258}" y="136" fill="#171513" opacity=".12" font-family="Grotesk800" font-size="58" text-anchor="end">{brand[:1]}</text><rect x="{x}" y="62" width="140" height="94" fill="url(#shine)" opacity=".28" style="animation:shimmer 8s {i*.8}s infinite"/></a>')
    return "".join(s)+"</svg>"

def svg_projects(d,icons):
    projects=d["reposList"][:4]
    while len(projects)<4: projects.append({"name":"Project spotlight","description":"Add a project description and its primary stack.","language":"Code","url":"https://github.com/"+USER,"stars":0})
    colors=[ORANGE,BLUSH,SAGE,BUTTER];s=[card_open(1280,226,"11 / PROJECTS · SELECTED REPOSITORIES")]
    if d["sample"]:s.append(text(1237,27,"SAMPLE DESCRIPTIONS",9,ORANGE,"mono",anchor="end"))
    for i,p in enumerate(projects):
        x=34+i*306;col=colors[i]
        tech=p.get("tech") or [p["language"]]
        chips="".join(f'<circle cx="{x+132+j*27}" cy="162" r="10" fill="#171513" opacity=".14"/>{icon(t,x+132+j*27,162,12,icons,"#171513")}' for j,t in enumerate(tech[:3]))
        s.append(f'<a href="{esc(p["url"])}" target="_blank"><rect x="{x}" y="62" width="286" height="130" rx="15" fill="{col}"/><text x="{x+18}" y="88" fill="#171513" font-family="Grotesk800" font-size="17">{esc(p["name"][:24])}</text><rect x="{x+220}" y="71" width="51" height="18" rx="9" fill="#171513" opacity=".13"/><text x="{x+245}" y="84" fill="#171513" font-family="Fragment" font-size="9" text-anchor="middle">PUBLIC</text><text x="{x+18}" y="113" fill="#171513" font-family="Grotesk500" font-size="12">{esc(p["description"][:39])}</text><text x="{x+18}" y="130" fill="#171513" font-family="Grotesk500" font-size="12">{esc(p["description"][39:78])}</text><rect x="{x+17}" y="151" width="88" height="22" rx="11" fill="#171513" opacity=".14"/><text x="{x+61}" y="166" fill="#171513" font-family="Fragment" font-size="10" text-anchor="middle">{esc(p["language"])}</text>{chips}<text x="{x+261}" y="168" fill="#171513" font-family="Fragment" font-size="11" text-anchor="end">★ {p["stars"]}</text></a>')
    return "".join(s)+"</svg>"

def svg_links(icons):
    items=[("Email","mailto:joywambui628@gmail.com"),("LinkedIn","https://www.linkedin.com/in/joyce-wandogi-0b9b803a5/"),("GitHub","https://github.com/JoyWambo"),("LeetCode","https://leetcode.com/"),("CodeChef","https://www.codechef.com/"),("GeeksforGeeks","https://www.geeksforgeeks.org/"),("HackerRank","https://www.hackerrank.com/")]
    s=[card_open(1280,155,"12 / LINKS · SAY HELLO")]
    for i,(name,url) in enumerate(items):
        x=38+i*174
        s.append(f'<a href="{esc(url)}" target="_blank"><rect x="{x}" y="62" width="158" height="40" rx="13" fill="#1A1C20" stroke="#34373D"/><circle cx="{x+23}" cy="82" r="12" fill="#292B30"/>{icon(name,x+23,82,14,icons)}<text x="{x+44}" y="87" fill="#F3EEE6" font-family="Fragment" font-size="12">{esc(name)}</text><path d="M{x+22} 109H{x+136}" stroke="{ORANGE}" stroke-width="2" opacity=".7"/></a>')
    phrase="Thanks for stopping by — let's build something that scales."
    s.append(f'<text x="640" y="137" text-anchor="middle" fill="#A29C94" font-family="Fragment" font-size="13">{esc(phrase)}<tspan fill="#FF8A3D">▌</tspan><animate attributeName="opacity" values="1;.65;1" dur="2s" repeatCount="indefinite"/></text>')
    return "".join(s)+"</svg>"

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    (ROOT/"profile"/"avatar.svg").write_text(fallback_avatar_svg()+"\n",encoding="utf-8")
    d=load_data()
    icon_names=["React","TypeScript","JavaScript","Node.js","Python","Git","Docker","PostgreSQL","Next.js","HTML","CSS","Tailwind CSS","Redux","Sass","shadcn/ui","Figma","Express","MongoDB","MySQL","Supabase","Firebase","GitHub Actions","Linux","Azure","Heroku","Render","TanStack","Expo","GitHub","LeetCode","CodeChef","GeeksforGeeks","HackerRank","LinkedIn","Email"]
    icons=ensure_icons(icon_names)
    cards=[("01-header.svg",svg_header(d,icons)),("02-about.svg",svg_about(d)),("03-tech-stack.svg",svg_tech(icons)),
        ("04a-stats.svg",svg_stats(d)),("04b-languages.svg",svg_lang(d)),("05-streak.svg",svg_streak(d)),
        ("06-contribution-tetris.svg",svg_tetris(d)),("07-activity.svg",svg_activity(d)),("08-trophies.svg",svg_trophies(d)),
        ("09-achievements.svg",svg_achievements(d)),("10-competitive.svg",svg_competitive()),("11-projects.svg",svg_projects(d,icons)),("12-links.svg",svg_links(icons))]
    for filename,svg in cards:
        if STATIC: svg=re.sub(r"<animate(?:Motion)?\b[^>]*/>","",svg)
        def measure_tag(match):
            opening,angle,inner,closing=match.group(1),match.group(2),match.group(3),match.group(4)
            if "textLength=" in opening:return match.group(0)
            family=re.search(r'font-family="([^"]+)"',opening); classes=re.search(r'class="([^"]+)"',opening)
            fam=family.group(1) if family else ""
            cls=classes.group(1) if classes else ""
            role="grotesk800" if "Grotesk800" in fam or "g800" in cls else "grotesk700" if "Grotesk700" in fam or "g700" in cls else "grotesk500" if "Grotesk500" in fam or "g500" in cls else "mono"
            sz=re.search(r'font-size="([0-9.]+)',opening);size=float(sz.group(1)) if sz else 12
            content=html.unescape(re.sub(r"<[^>]+>","",inner))
            if not content:return match.group(0)
            width=text_width(role,content,size)
            return f'{opening} textLength="{width:.2f}" lengthAdjust="spacingAndGlyphs"{angle}{inner}{closing}'
        svg=re.sub(r'(<text\b[^>]*)(>)(.*?)(</text>)',lambda m:measure_tag(m),svg,flags=re.S)
        rawtexts=re.findall(r"<text\b[^>]*>(.*?)</text>",svg,re.S)
        glyphs="".join(html.unescape(re.sub(r"<[^>]+>","",t)) for t in rawtexts)
        for role,fontfamily in (("grotesk500","Grotesk500"),("grotesk700","Grotesk700"),("grotesk800","Grotesk800"),("mono","Fragment")):
            marker=f"@font-face{{font-family:{fontfamily};src:url('"; pos=svg.find(marker)
            if pos<0: continue
            begin=pos+len(marker); end=svg.find("')",begin)
            if end>=0: svg=svg[:begin]+subset_font(role,glyphs)+svg[end:]
        (OUT/filename).write_text(svg+"\n",encoding="utf-8")
    readme='''<!-- Generated by profile/render.py. Edit the script, not this file. -->
<p align="center"><img src="profile/cards/01-header.svg" width="100%" alt="Joyce Wambui — profile header" /><br/><a href="https://github.com/JoyWambo"><img src="https://komarev.com/ghpvc/?username=JoyWambo&amp;color=FF8A3D&amp;style=flat" alt="Profile views" /></a></p>
<p align="center"><img src="profile/cards/02-about.svg" width="100%" alt="About Joyce" /></p>
<p align="center"><img src="profile/cards/03-tech-stack.svg" width="100%" alt="Technology stack" /></p>
<p align="center">
  <img src="profile/cards/04a-stats.svg" width="49%" alt="GitHub statistics" />
  <img src="profile/cards/04b-languages.svg" width="49%" alt="Most used languages" />
</p>
<p align="center"><img src="profile/cards/05-streak.svg" width="100%" alt="Contribution streak" /></p>
<p align="center"><img src="profile/cards/06-contribution-tetris.svg" width="100%" alt="Contribution calendar" /></p>
<p align="center"><img src="profile/cards/07-activity.svg" width="100%" alt="Recent contribution activity" /></p>
<p align="center"><img src="profile/cards/08-trophies.svg" width="100%" alt="GitHub trophy cabinet" /></p>
<p align="center"><img src="profile/cards/09-achievements.svg" width="100%" alt="GitHub achievements" /></p>
<p align="center"><img src="profile/cards/10-competitive.svg" width="100%" alt="Competitive programming platforms" /></p>
<p align="center"><img src="profile/cards/11-projects.svg" width="100%" alt="Selected projects" /></p>
<p align="center"><img src="profile/cards/12-links.svg" width="100%" alt="Contact and coding links" /></p>
'''
    (ROOT/"README.md").write_text(readme,encoding="utf-8")
    print(f"Rendered {len(cards)} SVG cards into {OUT.relative_to(ROOT)}"+(" (sample data)" if d["sample"] else " (live GitHub data)"))

if __name__=="__main__": main()
