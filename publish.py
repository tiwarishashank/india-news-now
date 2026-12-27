#!/usr/bin/env python3
"""Publish an India News Today episode. Usage: python3 publish.py SCRIPT.txt [--date YYYY-MM-DD] [--no-push]"""
import os,sys,re,json,time,html,shutil,subprocess,argparse,datetime,tempfile,urllib.request,urllib.error
from email.utils import format_datetime
from zoneinfo import ZoneInfo
REPO=os.path.dirname(os.path.abspath(__file__))
BASE="https://tiwarishashank.github.io/india-news-now/"
ENDPOINT="https://westus2.tts.speech.microsoft.com/cognitiveservices/v1"
VOICE="en-IN-Aarti:DragonHDLatestNeural"
# Feed <language>: must be a code from the RSS Board list (rssboard.org/rss-language-codes).
# "en-in" is not on it, and the TrueFans / Podcasting 2.0 index rejects the feed
# ("Provided language is not supported"). Keep plain "en"; the TTS voice stays en-IN.
FEED_LANGUAGE="en"
# ---- CONFIG: speaking speed. 1.00 = natural pace (current default), 1.10 = 10% faster. Applied with ffmpeg atempo (no pitch shift)
# ---- to the spoken part only (not the jingle or the fixed sign-off take). SSML <prosody rate> is not used: Dragon HD only partly honors it.
SPEED=1.10
KEEP=60
TITLE="India News Today"
AUTHOR="India News Today"
EMAIL="shashank.iitb@gmail.com"
DESC=("Daily India news in a few minutes, every morning. India News Today is a quick news briefing on Indian politics, "
      "the economy, Sensex and Nifty markets, the rupee, Bollywood and entertainment, and cricket, made for busy listeners in India "
      "and the Indian diaspora in the US, UK, Canada and around the world. New episode daily. "
      "Nisha is an AI-voiced newsreader; stories are researched and checked by an AI assistant from reputable Indian news outlets.")
ORD=["","first","second","third","fourth","fifth","sixth","seventh","eighth","ninth","tenth","eleventh","twelfth","thirteenth","fourteenth","fifteenth","sixteenth","seventeenth","eighteenth","nineteenth","twentieth","twenty-first","twenty-second","twenty-third","twenty-fourth","twenty-fifth","twenty-sixth","twenty-seventh","twenty-eighth","twenty-ninth","thirtieth","thirty-first"]
MONTHS={"jan":"January","feb":"February","mar":"March","apr":"April","may":"May","jun":"June","jul":"July","aug":"August","sep":"September","sept":"September","oct":"October","nov":"November","dec":"December"}
def smooth_title_pauses(t):
    """Drop the colon in 'Ramayana: Part One' so the voice does not pause between the title and Part."""
    return re.sub(r'\bRamayana:\s+(?=Part\b)', 'Ramayana ', t, flags=re.I)
def speak_dates(t):
    """Spell dates out for the voice: 'Oct. 20' / 'October 20th' -> 'October twentieth' (avoids the voice reading '20.' as a decimal)."""
    pat=r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b"
    def f(m):
        n=int(m.group(2))
        if not 1<=n<=31: return m.group(0)
        return MONTHS[m.group(1).lower()[:4] if m.group(1).lower().startswith("sept") else m.group(1).lower()[:3]]+" "+ORD[n]
    return re.sub(pat,f,t)
def sh(*a,**k): return subprocess.run(a,check=True,cwd=REPO,**k)
def ensure_ffmpeg():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        subprocess.run("sudo apt-get update && sudo apt-get install -y ffmpeg",shell=True,check=True)
def chunks(paras,limit=5000):
    out,cur=[],[]
    for p in paras:
        if cur and sum(len(x) for x in cur)+len(p)>limit: out.append(cur); cur=[]
        cur.append(p)
    if cur: out.append(cur)
    return out
PRON_FILE=os.path.join(REPO,"pronunciations.json")
def pronounce(t):
    """Wrap words listed in pronunciations.json in <phoneme> tags (DragonHD voices honor IPA phonemes)."""
    if not os.path.exists(PRON_FILE): return t
    for r in json.load(open(PRON_FILE,encoding="utf-8")).get("rules",[]):
        after={w.lower() for w in r.get("skip_after",[])}; before={w.lower() for w in r.get("skip_before",[])}
        def f(m):
            prev=re.findall(r"[A-Za-z']+",t[:m.start()][-30:]); nxt=re.findall(r"[A-Za-z']+",t[m.end():m.end()+30])
            if (prev and prev[-1].lower() in after) or (nxt and nxt[0].lower() in before): return m.group(0)
            if r.get("alias"): return f'<sub alias="{r["alias"]}">{m.group(0)}</sub>'
            return f'<phoneme alphabet="ipa" ph="{r["ipa"]}">{m.group(0)}</phoneme>'
        t=re.sub(rf"(?<![<\w]){re.escape(r['word'])}\b",f,t,flags=re.I)
    return t
def dehyphen(t):
    """A hyphen between a letter and a digit (Under-19, H-1B, 19-year) can make Aarti HD pause mid-phrase.
    Also drop hyphens in twenty-second / thirty-second so Aarti HD stresses the first syllable of 'second'.
    Speak them as spaces before pronunciation rules run (so hyphenated aliases stay intact)."""
    t=re.sub(r"(?<=[A-Za-z])[-\u2010-\u2015](?=[0-9])"," ",t)
    t=re.sub(r"(?<=[0-9])[-\u2010-\u2015](?=[A-Za-z])"," ",t)
    return re.sub(r"\b(twenty|thirty)[-\u2010-\u2015](second)\b",r"\1 \2",t,flags=re.I)
def ssml(paras):
    body='<break time="700ms"/>'.join(pronounce(dehyphen(html.escape(p,quote=False))) for p in paras)
    return ('<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="en-IN">'
            f'<voice name="{VOICE}" parameters="enhancePronunciation=true">{body}</voice></speak>')
def speech_key():
    key=(os.environ.get("AZURE_SPEECH_KEY") or "").strip()
    if not key:
        p="/home/box/.config/india-news-now/azure-speech-key"
        if os.path.isfile(p):
            with open(p,encoding="utf-8") as f: key=f.read().strip()
    if not key:
        raise SystemExit("AZURE_SPEECH_KEY is missing. Set the environment variable or write the key to /home/box/.config/india-news-now/azure-speech-key")
    return key
def tts(text_ssml,out):
    key=speech_key()
    for i in range(6):
        req=urllib.request.Request(ENDPOINT,data=text_ssml.encode(),method="POST",headers={
            "Ocp-Apim-Subscription-Key":key,"Content-Type":"application/ssml+xml",
            "X-Microsoft-OutputFormat":"audio-24khz-96kbitrate-mono-mp3","User-Agent":"india-news-now"})
        try:
            with urllib.request.urlopen(req,timeout=120) as r: open(out,"wb").write(r.read()); return
        except urllib.error.HTTPError as e:
            if e.code==429 or e.code>=500:
                time.sleep(int(e.headers.get("Retry-After") or 2**i*3)); continue
            raise SystemExit(f"TTS failed HTTP {e.code}: {e.read()[:300]!r}")
        except urllib.error.URLError: time.sleep(2**i*3)
    raise SystemExit("TTS failed after retries")
def duration(p):
    return float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",p]).strip())
JINGLE=os.path.join(REPO,"jingle.mp3")
SIGNOFF=os.path.join(REPO,"signoff.mp3")
SIGNOFF_TEXT="Follow the show so you never miss your daily India briefing. That's India News Today. I'm Nisha."
OVERLAP=0.3
OUTRO_GAP=0.6
MAX_SEC=238
def add_jingle(voice,jingle,out,overlap=OVERLAP):
    """Jingle at the start (crossfaded into the voice) and again at the end after a short pause; loudness-normalize to -16 LUFS."""
    subprocess.run(["ffmpeg","-y","-loglevel","error","-i",jingle,"-i",voice,"-filter_complex",
        f"[0:a]aresample=44100,aformat=channel_layouts=mono,asplit=2[j][j2];[1:a]aresample=44100,aformat=channel_layouts=mono[v];"
        f"[j][v]acrossfade=d={overlap}:c1=tri:c2=tri[a];anullsrc=r=44100:cl=mono,atrim=0:{OUTRO_GAP}[s];"
        f"[a][s][j2]concat=n=3:v=0:a=1,loudnorm=I=-16:TP=-1.5:LRA=11[o]",
        "-map","[o]","-ar","44100","-ac","1","-b:a","96k",out],check=True)
def hms(s): s=int(round(s)); return f"{s//3600:02d}:{s%3600//60:02d}:{s%60:02d}"
def x(s): return html.escape(s,quote=True)
def episode_mp3_url(date): return f"{BASE}episodes/{date}.mp3"
def episode_page_url(date): return f"{BASE}episodes/{date}.html"
def write_episode_pages(eps):
    """Write a simple public HTML page per episode so item <link> is a webpage, not the MP3."""
    dstdir=f"{REPO}/episodes"; os.makedirs(dstdir, exist_ok=True)
    keep={e["date"] for e in eps}
    for e in eps:
        page=f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{x(e['title'])} — {x(TITLE)}</title>
<link rel="alternate" type="application/rss+xml" title="{x(TITLE)}" href="{BASE}feed.xml">
</head>
<body>
<p><a href="{BASE}">{x(TITLE)}</a></p>
<h1>{x(e['title'])}</h1>
<p>{x(e['description'])}</p>
<audio controls preload="none" src="{episode_mp3_url(e['date'])}"></audio>
<p>Narration is AI-generated.</p>
<p><a href="{BASE}feed.xml">RSS feed</a></p>
</body>
</html>
"""
        open(f"{dstdir}/{e['date']}.html","w",encoding="utf-8").write(page)
    for name in os.listdir(dstdir):
        if name.endswith(".html") and name[:-5] not in keep:
            os.remove(f"{dstdir}/{name}")
def build_feed(eps):
    now=format_datetime(datetime.datetime.now(datetime.timezone.utc))
    items=[]
    for e in eps:
        items.append(f"""  <item>
    <title>{x(e['title'])}</title>
    <link>{episode_page_url(e['date'])}</link>
    <description>{x(e['description'])}</description>
    <itunes:summary>{x(e['description'])}</itunes:summary>
    <author>{EMAIL} ({x(AUTHOR)})</author>
    <itunes:author>{x(AUTHOR)}</itunes:author>
    <guid isPermaLink="false">india-news-now-{e['date']}</guid>
    <pubDate>{e['pubDate']}</pubDate>
    <enclosure url="{episode_mp3_url(e['date'])}" length="{e['length']}" type="audio/mpeg"/>
    <itunes:duration>{e['duration']}</itunes:duration>
    <itunes:image href="{BASE}cover-navy.jpg"/>
    <itunes:episodeType>full</itunes:episodeType>
    <itunes:explicit>false</itunes:explicit>
  </item>""")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" xmlns:atom="http://www.w3.org/2005/Atom" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel>
  <title>{x(TITLE)}</title>
  <link>{BASE}</link>
  <atom:link href="{BASE}feed.xml" rel="self" type="application/rss+xml"/>
  <description>{x(DESC)}</description>
  <itunes:summary>{x(DESC)}</itunes:summary>
  <language>{FEED_LANGUAGE}</language>
  <copyright>© {datetime.date.today().year} Shashank Tiwari</copyright>
  <lastBuildDate>{now}</lastBuildDate>
  <itunes:author>{x(AUTHOR)}</itunes:author>
  <managingEditor>{EMAIL} ({x(AUTHOR)})</managingEditor>
  <itunes:owner><itunes:name>{x(AUTHOR)}</itunes:name><itunes:email>{EMAIL}</itunes:email></itunes:owner>
  <itunes:image href="{BASE}cover-navy.jpg"/>
  <image><url>{BASE}cover-navy.jpg</url><title>{x(TITLE)}</title><link>{BASE}</link></image>
  <itunes:category text="News"><itunes:category text="Daily News"/></itunes:category>
  <itunes:explicit>false</itunes:explicit>
  <itunes:type>episodic</itunes:type>
  <!-- Synthetic voice: Nisha (Microsoft Azure text-to-speech, en-IN-Aarti DragonHD). -->
{chr(10).join(items)}
</channel>
</rss>
"""
def git_net(*args,attempts=5,timeout=120):
    """Run a networked git command with a timeout and retries (backoff 30/60/120/240s)."""
    waits=[30,60,120,240]
    for i in range(attempts):
        try:
            r=subprocess.run(["git",*args],cwd=REPO,timeout=timeout)
            if r.returncode==0: return
            why=f"exit {r.returncode}"
        except subprocess.TimeoutExpired: why=f"timed out after {timeout}s"
        if i<attempts-1:
            w=waits[min(i,len(waits)-1)]
            print(f"git {' '.join(args)} failed ({why}); retry {i+2}/{attempts} in {w}s",file=sys.stderr); time.sleep(w)
    raise SystemExit(f"ERROR: git {' '.join(args)} failed after {attempts} attempts ({why}); episode built locally but NOT published")
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("script"); ap.add_argument("--date"); ap.add_argument("--no-push",action="store_true"); ap.add_argument("--headline",help="episode title headline, e.g. 'Dhoni retires from IPL, Quad meets in Manila'")
    a=ap.parse_args()
    ensure_ffmpeg()
    date=a.date or datetime.datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
    d=datetime.date.fromisoformat(date)
    text=open(a.script,encoding="utf-8").read()
    paras=[re.sub(r"\s+"," ",p).strip() for p in re.split(r"\n\s*\n",text) if p.strip()]
    if len(paras)<=1: paras=[l.strip() for l in text.splitlines() if l.strip()]
    paras=[smooth_title_pauses(speak_dates(p)) for p in paras]
    os.makedirs(f"{REPO}/episodes",exist_ok=True); os.makedirs(f"{REPO}/scripts",exist_ok=True)
    mp3=f"{REPO}/episodes/{date}.mp3"
    with tempfile.TemporaryDirectory() as td:
        parts=[]
        # The closing lines use a fixed pre-approved take (signoff.mp3) with a falling, statement-like ending,
        # because the HD voice sometimes reads "I'm Nisha." with a rising, question-like tone.
        # Current take, approved Dec 1, 2026, is SIGNOFF_TEXT.
        speak=paras
        use_signoff=os.path.exists(SIGNOFF) and paras and re.sub(r"[^a-z]","",paras[-1].lower()).endswith(re.sub(r"[^a-z]","",SIGNOFF_TEXT.lower()))
        if use_signoff:
            last=paras[-1]; idx=last.lower().rfind(SIGNOFF_TEXT.lower().split(".")[0])
            rest=last[:idx].strip() if idx>0 else ""
            speak=paras[:-1]+([rest] if rest else [])
        for i,c in enumerate(chunks(speak)):
            p=f"{td}/p{i}.mp3"; tts(ssml(c),p); parts.append(p)
        n_voice=len(parts)
        if use_signoff:
            sil=f"{td}/sil.mp3"
            subprocess.run(["ffmpeg","-y","-loglevel","error","-f","lavfi","-i","anullsrc=r=44100:cl=mono","-t","0.7","-ar","44100","-ac","1","-b:a","96k",sil],check=True)
            parts+= [sil,SIGNOFF]; print("fixed sign-off take appended")
        if SPEED!=1.0 and parts:
            fast=[]
            for i,p in enumerate(parts[:n_voice]):
                q=f"{td}/fast{i}.mp3"
                subprocess.run(["ffmpeg","-y","-loglevel","error","-i",p,"-filter:a",f"aresample=44100,aformat=channel_layouts=mono,atempo={SPEED:.4f}","-ar","44100","-ac","1","-b:a","96k",q],check=True)
                fast.append(q)
            fast+=parts[n_voice:]   # silence + fixed sign-off take stay at their recorded speed
            parts=fast; print(f"speed x{SPEED:.2f} applied to the voice (atempo)")
        if len(parts)==1: shutil.copy(parts[0],mp3)
        else:
            open(f"{td}/l.txt","w").write("".join(f"file '{p}'\n" for p in parts))
            subprocess.run(["ffmpeg","-y","-loglevel","error","-f","concat","-safe","0","-i",f"{td}/l.txt","-ar","44100","-ac","1","-b:a","96k",mp3],check=True)
        if os.path.exists(JINGLE):
            v=f"{td}/voice.mp3"; shutil.move(mp3,v); add_jingle(v,JINGLE,mp3); print("jingle added")
    dur=duration(mp3)
    if dur>MAX_SEC:
        bar="!"*70
        print(f"{bar}\nWARNING: episode is {dur:.1f}s ({hms(dur)}), over the {MAX_SEC}s guard; trim the script next time (news-driven length up to 3:55, never over 4:00)\n{bar}",file=sys.stderr)
    else: print(f"duration {dur:.1f}s")
    sp=f"{REPO}/scripts/{date}.txt"
    if os.path.abspath(a.script)!=os.path.abspath(sp): shutil.copy(a.script,sp)
    mf=f"{REPO}/episodes.json"
    eps=json.load(open(mf)) if os.path.exists(mf) else []
    eps=[e for e in eps if e["date"]!=date]
    pub=datetime.datetime.combine(d,datetime.time(6,47),ZoneInfo("America/Los_Angeles"))
    summary=paras[1] if len(paras)>1 else paras[0]
    eps.append({"date":date,"title":(f"{a.headline.strip()} | {d.strftime('%a, %b')} {d.day}" if a.headline else f"India News Today – {d.strftime('%A, %B')} {d.day}, {d.year}"),
        "description":(summary[:400]+("…" if len(summary)>400 else "")),
        "pubDate":format_datetime(pub),"length":os.path.getsize(mp3),"duration":hms(duration(mp3))})
    eps.sort(key=lambda e:e["date"],reverse=True)
    keep,old=eps[:KEEP],eps[KEEP:]
    for e in old:
        for f in (f"{REPO}/episodes/{e['date']}.mp3",f"{REPO}/scripts/{e['date']}.txt",f"{REPO}/episodes/{e['date']}.html"):
            if os.path.exists(f): os.remove(f)
    keepd={e["date"] for e in keep}
    for f in os.listdir(f"{REPO}/episodes"):
        if f.endswith(".mp3") and f[:-4] not in keepd: os.remove(f"{REPO}/episodes/{f}")
        if f.endswith(".html") and f[:-5] not in keepd: os.remove(f"{REPO}/episodes/{f}")
    json.dump(keep,open(mf,"w"),indent=1,ensure_ascii=False)
    open(f"{REPO}/feed.xml","w",encoding="utf-8").write(build_feed(keep))
    import xml.dom.minidom; xml.dom.minidom.parse(f"{REPO}/feed.xml")
    write_episode_pages(keep)
    if not os.path.exists(f"{REPO}/.nojekyll"): open(f"{REPO}/.nojekyll","w").close()
    if a.no_push: print("built",mp3); return
    sh("git","add","-A")
    if subprocess.run(["git","diff","--cached","--quiet"],cwd=REPO).returncode:
        sh("git","commit","-q","-m",f"Episode {date}")
    if subprocess.run(["git","ls-remote","--exit-code","--heads","origin","main"],cwd=REPO,capture_output=True,timeout=120).returncode==0:
        git_net("pull","-q","--rebase","origin","main")
    git_net("push","-q","origin","HEAD:main")
    print("published",BASE+f"episodes/{date}.mp3")
if __name__=="__main__": main()
