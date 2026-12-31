#!/usr/bin/env python3
"""How well does a player's pace during a game foretell the final yardage? Uses this season's finished games and FanDuel's lines from 75 minutes before kickoff. Changes nothing.
First download into the current folder, from github.com/nflverse/nflverse-data/releases/download:  pbp/play_by_play_2026.csv.gz as pbp26.csv.gz  and  rosters/roster_2026.csv as ros.csv
pace: yards so far / minutes played x 60.   steady: yards so far + the line x the share of the game left."""
import sys,json,glob,os
A=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))+'/'; sys.path.insert(0,A); sys.dont_write_bytecode=True
import numpy as np,pandas as pd
from nfl_features import nm
fl=lambda n:' '.join(reversed([x.strip() for x in n.split(',',1)])) if ',' in n else n
N={**json.load(open(A+'football/names.json')),**json.load(open(A+'football/state.json'))['names']}; N={k:nm(fl(v)) for k,v in N.items()}
ro=pd.read_csv('ros.csv',low_memory=False); ro=ro[ro.gsis_id.notna()]
ID={}
for i,n,t in zip(ro.gsis_id,ro.full_name,ro.team): ID.setdefault(nm(n),set()).add(i)
c='game_id week posteam home_score away_score game_seconds_remaining passer_player_id receiver_player_id rusher_player_id lateral_receiver_player_id passing_yards receiving_yards rushing_yards qtr total_home_score total_away_score home_team'.split()
p=pd.read_csv('pbp26.csv.gz',usecols=c,low_memory=False)
p['el']=np.where(p.qtr>4,61.,60-p.game_seconds_remaining/60)
R=[]; inplay={g:set(x.passer_player_id.dropna())|set(x.receiver_player_id.dropna())|set(x.rusher_player_id.dropna()) for g,x in p.groupby('game_id')}
G={}
for k,i,y in (('pass','passer_player_id','passing_yards'),('rec','receiver_player_id','receiving_yards'),('rush','rusher_player_id','rushing_yards')):
    for (g,q),x in p[p[y].notna()&p[i].notna()].groupby(['game_id',i]): G[g,q,k]=(x.el.values,x[y].values)
score={g:x[['el','total_home_score','total_away_score','home_team']].values for g,x in p.groupby('game_id')}
team={}
for f in sorted(glob.glob(A+'grades/nfl/2026_*.json')):
    g=f.split('/')[-1][:-5]
    if g not in inplay: continue
    for r in json.load(open(f))['rows']:
        if r['k']=='td' or not r.get('f') or r['pid'] not in N: continue
        i=ID.get(N[r['pid']],set())&inplay[g]
        if len(i)!=1: continue
        e,y=G.get((g,next(iter(i)),r['k']),(np.array([]),np.array([])))
        for t in (15,22.5,30,37.5,45,52.5): R.append((g,int(g[5:7]),r['k'],r['f'][0],t,y[e<=t].sum(),y.sum()))
d=pd.DataFrame(R,columns='g wk k line t now fin'.split())
print(len(d)//6,'lines',d.g.nunique(),'games'); print('median fin-line by stat',d[d.t==15].groupby('k').apply(lambda x:(x.fin-x.line).median()).to_dict())
d['pace']=d.now*60/d.t; d['steady']=d.now+d.line*(1-d.t/60)
tr=d[d.wk<=8]; te=d[d.wk>8].copy(); te['fit']=np.nan
for (k,t),x in tr.groupby(['k','t']):
    best=min(((x.now+(1-t/60)*((1-w)*x.line+w*x.pace)-x.fin).abs().mean(),w) for w in np.arange(0,1.01,.05)); m=(te.k==k)&(te.t==t); y=te[m]; te.loc[m,'fit']=y.now+(1-t/60)*((1-best[1])*y.line+best[1]*y.pace); print(k,t,'weight on own pace %.2f'%best[1],end='; ')
print()
for c in ('line','pace','steady','fit'): te['e_'+c]=(te[c]-te.fin).abs()
print(te.groupby(['k','t'])[['e_line','e_pace','e_steady','e_fit']].mean().round(1))
h=te[te.t==30]; 
for a,b in (('pace','steady'),('steady','fit')):
    q=(h['e_'+a]-h['e_'+b]).groupby(h.g).agg(['sum','size']); m=q['sum'].sum()/q['size'].sum(); se=np.sqrt(((q['sum']-m*q['size'])**2).sum())/q['size'].sum(); wk=(h['e_'+a]-h['e_'+b]).groupby(h.wk).mean(); print(a,'minus',b,'at half: %.2f +/- %.2f'%(m,se),'weeks better',(wk>0).sum(),'of',len(wk))
print('how often finishes over, half time, weeks 9+:')
h=h.assign(pr=h.pace/h.line,sr=h.steady/h.line)
for c in ('pr','sr'): print(c,h.groupby(pd.cut(h[c],[-9,.5,.75,.9,1.1,1.25,1.5,99])).apply(lambda x:pd.Series(dict(n=len(x),over=round((x.fin>x.line).mean(),3)))).to_string())
