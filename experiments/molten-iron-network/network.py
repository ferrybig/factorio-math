"""Quality network LP: legendary iron plate from molten iron. Stages are switchable so routes can be compared.

Run `python3 experiments/molten-iron-network/network.py` for the molten iron per legendary plate of
each route, `costs.py` (same folder) for machines, modules, tiles and power. See README.md."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))   # repo root
import numpy as np
from scipy.optimize import linprog
import quality_tool as qt
from webapp import service as svc
T=5
args=svc.to_tool_args(svc.DEFAULT_OPTIONS)
recipes,raw=qt.load_data(); R={r['name']:r for r in recipes}
M={m['name']:m for m in qt.build_machine_index(raw)}
foundry, asm, rec = M['foundry'], M['assembling-machine-3'], M['recycler']
qe=args.quality_effect
Pf, Pa, Rc = qt.transition(4*qe), qt.transition(4*qe), qt.transition(4*qe)
# molten iron per normal plate from a 4-productivity foundry (casting-iron: 20 MI -> 2 plates)
p_plate=foundry['base_prod']+4*args.prod_effect
MI_PLATE=20/(2*(1+p_plate))

def solve(stages, mi_plate=MI_PLATE):
    names=[]; 
    def add(n): names.append(n); return len(names)-1
    idx={}
    if 'ext' in stages: idx['e',]=add('e')
    if 'f1' in stages: idx['f1',]=add('f1')
    for t in range(T):
        if 'f2' in stages: idx['f2',t]=add(f'f2_{t}')
        if 'h' in stages: idx['h',t]=add(f'h_{t}')
        if 'c' in stages and t<T-1: idx['c',t]=add(f'c_{t}')
        if t<T-1: idx['a',t]=add(f'a_{t}')
        idx['g',t]=add(f'g_{t}')
        if 'c' in stages: idx['rc',t]=add(f'rc_{t}')
    n=len(names)
    G=lambda *k: idx.get(k)
    A=[];b=[]
    def row(): return np.zeros(n)
    def put(r,k,v):
        if k is not None: r[k]+=v
    for t in range(T):
        # pipes: demand <= supply
        r=row()
        put(r,G('f2',t),10); put(r,G('h',t),10)
        put(r,G('f1'),-Pf[0,t])
        for s in range(T-1): put(r,G('a',s),-Pa[s,t])
        for s in range(T): put(r,G('g',s),-1.25*Rc[s,t])
        A.append(r);b.append(0)
        # plates (not legendary kept): demand <= supply
        if t<T-1:
            r=row()
            put(r,G('h',t),5); put(r,G('a',t),1); put(r,G('c',t),8)
            if t==0: put(r,G('e'),-1)
            for s in range(T): put(r,G('g',s),-0.625*Rc[s,t])
            for s in range(T): put(r,G('rc',s),-2*Rc[s,t])
            A.append(r);b.append(0)
        # ptg: recycled <= made
        r=row(); put(r,G('g',t),1)
        for s in range(T):
            put(r,G('f2',s),-2*Pf[s,t]); put(r,G('h',s),-2*Pa[s,t])
        A.append(r);b.append(0)
        # chests: recycled <= made
        if 'c' in stages:
            r=row(); put(r,G('rc',t),1)
            for s in range(T-1): put(r,G('c',s),-Pa[s,t])
            A.append(r);b.append(0)
    cost=row(); put(cost,G('f1'),10); put(cost,G('e'),mi_plate)
    for t in range(T): put(cost,G('f2',t),50)
    out=row()
    for s in range(T): put(out,G('g',s),0.625*Rc[s,T-1]); put(out,G('rc',s),2*Rc[s,T-1])
    r=linprog(cost,A_ub=np.vstack(A+[-out]),b_ub=np.array(b+[-1.0]),bounds=(0,None),method='highs')
    if r.status: return None
    return {k:r.x[i] for k,i in idx.items()}, r.fun, names
if __name__=='__main__':
    print('MI per normal plate (4P foundry, p=%.2f): %.2f'%(p_plate,MI_PLATE))
    for label,st in [('pipe-to-ground, foundry cast only (your route)',{'f1','f2'}),
                     ('pipe-to-ground, assembler recipe, plates in',{'ext','h'}),
                     ('iron chest, plates in',{'ext','c'}),
                     ('everything allowed',{'ext','f1','f2','h','c'})]:
        res=solve(st)
        if res is None: print(label,'infeasible'); continue
        x,mi,_=res
        used={k:round(v,2) for k,v in x.items() if v>1e-6 and k[0] in('e','f1')}
        print(f"{label:50} MI per legendary plate {mi:8.1f}", 'ext plates',round(x.get('e',0),1) if 'e' in x else '')
