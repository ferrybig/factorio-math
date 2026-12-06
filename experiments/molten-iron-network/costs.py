import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import network as net
import quality_tool as qt   # repo root, put on the path by network.py
T=5; R=net.R; foundry,asm,rec=net.foundry,net.asm,net.rec
tm=lambda n:R[n].get('energy_required') or 0.5
def need(crafts,time,machine):
    sp=machine['speed']*max(qt.MIN_SPEED,1-0.05*machine['slots'])
    return crafts*time/sp
def metrics(x):
    g=lambda *k:x.get(k,0.0)
    n_f=need(g('f1',),tm('casting-pipe'),foundry)+sum(need(g('f2',t),tm('casting-pipe-to-ground'),foundry) for t in range(T))
    n_a=sum(need(g('h',t),tm('pipe-to-ground'),asm)+need(g('a',t),tm('pipe'),asm)+need(g('c',t),tm('iron-chest'),asm) for t in range(T))
    n_r=sum(need(g('g',t),tm('pipe-to-ground-recycling'),rec)+need(g('rc',t),tm('iron-chest-recycling'),rec) for t in range(T))
    e=g('e',)
    # plate foundries: all-productivity, with the tool's beacon assumption
    crafts=e/(2*(1+net.p_plate))
    c_arr=np.zeros(T); c_arr[0]=crafts
    if e>0:
        pu=qt.modules_for_target_rate(c_arr,c_arr,np.zeros(T),1,foundry,tm('casting-iron'),0,4,rec,0.5,1.0,target_rate=1.0,beacons=qt.default_beacons(foundry,'Nauvis'),speed_effect=net.args.speed_effect)
        n_pf=sum(pu['craft_machines']); pf_size=pu['size']; pf_pow=pu['power_w']; pf_mods=pu['modules_needed']
    else: n_pf=pf_size=pf_pow=pf_mods=0
    q_mods=4*(n_f+n_a+n_r)
    size=qt.estimate_size('foundry',n_f,0)+qt.estimate_size('assembling-machine-3',n_a,0)+qt.recycler_size(n_r)+pf_size
    power=n_f*foundry['energy']+n_a*asm['energy']+n_r*rec['energy']+pf_pow
    mi=10*g('f1',)+e*net.MI_PLATE+50*sum(g('f2',t) for t in range(T))
    return dict(mi=mi,plates_in=e,qfoundry=n_f,qasm=n_a,rec=n_r,plate_foundry=n_pf,mods=q_mods+pf_mods,tiles=size,mw=power/1e6)
if __name__=='__main__':
    print(f"{'route':44} {'MI/leg':>7} {'plates':>7} {'Qfound':>7} {'Qasm':>6} {'recyc':>6} {'plateF':>6} {'modules':>8} {'tiles':>7} {'MW':>6}")
    for label,st in [('iron chest (plates from foundry)',{'ext','c'}),
                     ('pipe-to-ground, casting only (yours)',{'f1','f2'}),
                     ('ptg: asm recipe normal, casting higher',{'ext','f2','h'}),
                     ('everything allowed',{'ext','f1','f2','h','c'}),
                     ('pipe-to-ground, asm recipe only',{'ext','h'})]:
        x,mi,_=net.solve(st); m=metrics(x)
        print(f"{label:44} {m['mi']:7.0f} {m['plates_in']:7.1f} {m['qfoundry']:7.1f} {m['qasm']:6.1f} {m['rec']:6.1f} {m['plate_foundry']:6.1f} {m['mods']:8.0f} {m['tiles']:7.0f} {m['mw']:6.1f}")
