"""Quality upcycling loop solver (craft -> recycle -> craft), tiers 1..5.
Everything is linear, so results scale with the number of normal-quality machines."""
import numpy as np

def transition(q, skip=0.1, top=5):
    M = np.zeros((top, top))
    for s in range(1, top + 1):
        for t in range(s, top + 1):
            if s == top:      M[s-1, t-1] = 1.0
            elif t == s:      M[s-1, t-1] = 1 - q
            elif t < top:     M[s-1, t-1] = q * (1 - skip) * skip ** (t - s - 1)
            else:             M[s-1, t-1] = q * skip ** (top - 1 - s)
    return M

def solve(crafts_normal, out_per_craft, ret_per_item, q_craft, q_rec,
          recycle_top=True, feed_top=False, top=5, iters=5000):
    """crafts_normal : crafts/s done by the normal-tier machines (given)
       out_per_craft : items made per craft INCLUDING productivity
       ret_per_item  : ingredient sets returned per recycled item (0.25 / base output count)
       recycle_top   : recycle the top-tier item (True: its ingredients are the product)
       feed_top      : feed top-tier ingredients back into top-tier crafting
    returns dict of per-tier arrays"""
    Pl, Rc = transition(q_craft, top=top), transition(q_rec, top=top)
    c = np.zeros(top); c[0] = crafts_normal
    for _ in range(iters):
        S = out_per_craft * (c @ Pl)                 # items produced per tier
        R = S.copy()
        if not recycle_top: R[top-1] = 0
        I = ret_per_item * (R @ Rc)                  # ingredient sets returned per tier
        new = I.copy(); new[0] = crafts_normal
        if not feed_top: new[top-1] = 0
        if np.allclose(new, c, atol=1e-15, rtol=0): c = new; break
        c = new
    S = out_per_craft * (c @ Pl); R = S.copy()
    if not recycle_top: R[top-1] = 0
    I = ret_per_item * (R @ Rc)
    return dict(crafts=c, produced=S, recycled=R, sets_returned=I)

if __name__ == "__main__":
    # Turbo underground belt: 2 s, 2 EUB + 40 W + 40 lube -> 2 turbo, foundry +50%
    foundry_speed = 4 * 2.5 * (1 - 4 * 0.05)         # legendary foundry, 4 quality modules (-5% speed each)
    crafts_per_foundry = foundry_speed / 2.0           # 4 crafts/s
    eta = 2 * 1.5                                      # 3 turbo per craft
    a = 0.25 / 2                                       # 0.125 sets per recycled turbo
    base = solve(crafts_per_foundry, eta, a, 0.25, 0.25)
    leg_W = base["sets_returned"][4] * 40
    k = (100/60) / leg_W
    print("one normal foundry -> legendary W/s", round(leg_W, 4), "| scale for 100/min:", round(k, 4))
    c, S, I = base["crafts"]*k, base["produced"]*k, base["sets_returned"]*k
    print("foundries (exact) per tier", (c/crafts_per_foundry).round(4))
    print("crafts/s per tier", c.round(4))
    print("turbo produced/s per tier", S.round(4), "total", S.sum().round(3))
    print("recyclers @8/s", (S.sum()/8).round(3), " @16/s", (S.sum()/16).round(3))
    print("per-tier recycled/s -> recyclers @8:", (S/8).round(3), "@16:", (S/16).round(3))
    print("sets returned/s per tier", I.round(4))
    ext_sets = c[0] - I[0]
    print("external normal W/s", round(ext_sets*40,2), " EUB/s", round(ext_sets*2,3), " lube/s total", round(c.sum()*40,1))
    print("W/s by tier (returned):", (I*40).round(3))
    print("EUB/s by tier (returned):", (I*2).round(4), "-> legendary EUB waste/s", round(I[4]*2,4))
    print("legendary W/s", round(I[4]*40,4), " normal W in per legendary W", round(ext_sets*40/(I[4]*40),2))
    print("W returned (non-legendary) consumed by tiers:", (c[1:4]*40).round(3))
    print()
    print("Sensitivity: normal W input per legendary W")
    qs = [0.0625, 0.125, 0.1875, 0.25]
    print("rows q_foundry, cols q_recycler", qs)
    for qf in qs:
        row = []
        for qr in qs:
            r = solve(crafts_per_foundry, eta, a, qf, qr)
            row.append(round((crafts_per_foundry - r["sets_returned"][0]) / r["sets_returned"][4], 2))
        print(qf, row)
