import json,random,subprocess,sys,csv,glob,math
files=sorted(glob.glob('/home/claude/data/ITHackathon/train/*.json'))
random.seed(2026);sample=sorted(random.sample(files,int(sys.argv[1])))
w=csv.writer(open('results.csv','w'));w.writerow(['file','pieces_per_set','A_set_m2','n','util','WA','blocks','time_s'])
for f in sample:
    d=json.load(open(f));ps=sum(p['quantity'] for p in d['pieces'])
    r=subprocess.run(['python3','-I','solve.py',f,'out/'+f.split('/')[-1],'--budget','100','--threads','2','--sparrow','/home/claude/ext/sparrow/target/release/sparrow'],capture_output=True,text=True)
    try: j=json.loads(r.stdout.strip().splitlines()[-1])
    except Exception: print('FAIL',f,r.stderr[-300:]);continue
    A=(9e6-j['WA'])/max(j['n'],1)/1e6
    w.writerow([f.split('/')[-1],ps,round(A,4),j['n'],j['util'],round(j['WA']),'+'.join(map(str,j['blocks'])),j['time_s']]);sys.stdout.flush()
    print(f.split('/')[-1],j['n'],j['util'],j['time_s'],r.stderr.strip()[-200:],flush=True)
