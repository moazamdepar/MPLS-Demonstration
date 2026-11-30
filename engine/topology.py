import random
from .network import Network
def build_sample_network():
    net=Network()
    for i in range(1,7):
        net.add_router('R%d'%i,'10.0.%d.0/24'%i)
    links=[('R1','R2',1),('R2','R3',1),('R3','R4',1),('R1','R5',2),('R5','R6',2),('R6','R4',2),('R3','R6',2),('R2','R5',3)]
    for a,b,c in links:
        net.add_link(a,b,c)
    net.converge()
    return net
def build_random_network(n,m,seed=None,max_cost=9):
    if n<2 or n>20:
        raise ValueError('Routers must be between 2 and 20')
    max_links=n*(n-1)//2
    if m<n-1 or m>max_links:
        raise ValueError('Links must be between %d and %d for %d routers'%(n-1,max_links,n))
    rng=random.Random(seed)
    net=Network()
    for i in range(1,n+1):
        net.add_router('R%d'%i,'10.0.%d.0/24'%i)
    pairs=set()
    for i in range(2,n+1):
        pairs.add((rng.randint(1,i-1),i))
    others=[(a,b) for a in range(1,n+1) for b in range(a+1,n+1) if (a,b) not in pairs]
    rng.shuffle(others)
    pairs.update(others[:m-len(pairs)])
    for a,b in sorted(pairs):
        net.add_link('R%d'%a,'R%d'%b,rng.randint(1,max_cost))
    net.converge()
    return net