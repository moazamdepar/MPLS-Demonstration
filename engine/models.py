import ipaddress

IMPLICIT_NULL = 3
FIRST_LABEL = 16


class MPLSHeader:
    """RFC 3032 MPLS 32-bit Shim Header representation:
    - Label: 20 bits (0 - 1,048,575)
    - Traffic Class / EXP: 3 bits (0 - 7)
    - Bottom of Stack (S): 1 bit (0 or 1)
    - Time to Live (TTL): 8 bits (0 - 255)
    """

    def __init__(self, label: int, tc: int = 0, s: int = 1, ttl: int = 64):
        self.label = int(label) & 0xFFFFF
        self.tc = int(tc) & 0x7
        self.s = 1 if s else 0
        self.ttl = int(ttl) & 0xFF

    def to_int(self) -> int:
        """Encode into 32-bit unsigned integer."""
        return (self.label << 12) | (self.tc << 9) | (self.s << 8) | self.ttl

    @classmethod
    def from_int(cls, raw: int) -> "MPLSHeader":
        """Decode from 32-bit unsigned integer."""
        raw = int(raw)
        label = (raw >> 12) & 0xFFFFF
        tc = (raw >> 9) & 0x7
        s = (raw >> 8) & 0x1
        ttl = raw & 0xFF
        return cls(label=label, tc=tc, s=s, ttl=ttl)

    def to_dict(self) -> dict:
        return {
            'label': self.label,
            'tc': self.tc,
            's': self.s,
            'ttl': self.ttl,
            'raw_hex': f"0x{self.to_int():08X}",
            'raw_int': self.to_int()
        }

    def __repr__(self):
        return f"<MPLSHeader label={self.label} tc={self.tc} s={self.s} ttl={self.ttl} (0x{self.to_int():08X})>"

    def __eq__(self, other):
        if isinstance(other, int):
            return self.label == other
        if isinstance(other, MPLSHeader):
            return (self.label, self.tc, self.s, self.ttl) == (other.label, other.tc, other.s, other.ttl)
        return False

    def __hash__(self):
        return hash(self.label)

    def __int__(self):
        return self.label

    def __index__(self):
        return self.label


TRAFFIC_CLASSES = {
    'VOICE': {'exp': 5, 'name': 'Voice (EF)', 'desc': 'Expedited Forwarding (Strict Priority)'},
    'VIDEO': {'exp': 4, 'name': 'Video (AF41)', 'desc': 'Assured Forwarding (Medium Priority)'},
    'BEST_EFFORT': {'exp': 0, 'name': 'Best Effort (BE)', 'desc': 'Default Best Effort (Lowest Priority)'}
}


class Packet:
    def __init__(self, src, dst_ip, ttl=64, traffic_class='BEST_EFFORT', exp=None):
        self.src = src
        self.dst_ip = dst_ip
        self.ttl = ttl
        self.traffic_class = traffic_class.upper() if isinstance(traffic_class, str) else 'BEST_EFFORT'
        if exp is not None:
            self.exp = int(exp) & 0x7
        else:
            self.exp = TRAFFIC_CLASSES.get(self.traffic_class, {}).get('exp', 0)
        self.labels = []

    def push_label(self, label: int, tc: int = None, ttl: int = None):
        """Push an MPLS shim header. Bottom-of-stack S=1 for the first label, S=0 otherwise."""
        t = self.ttl if ttl is None else ttl
        tc_val = self.exp if tc is None else tc
        is_bottom = (len(self.labels) == 0)
        hdr = MPLSHeader(label=label, tc=tc_val, s=1 if is_bottom else 0, ttl=t)
        self.labels.append(hdr)
        return hdr

    def pop_label(self):
        """Pop the top MPLS shim header."""
        if self.labels:
            return self.labels.pop()
        return None

class RSVPTunnel:
    """Represents an active RSVP-TE Traffic Engineering tunnel (RFC 3209)."""
    def __init__(self, tunnel_id: int, src: str, dst: str, bandwidth: float, ero: list = None):
        self.tunnel_id = tunnel_id
        self.src = src
        self.dst = dst
        self.bandwidth = float(bandwidth)
        self.ero = ero or []
        self.labels = {}  # router -> {'in_label': int, 'out_label': int, 'next_hop': str}
        self.status = 'up'
        self.messages = []  # PATH and RESV message sequence records

    def to_dict(self) -> dict:
        return {
            'tunnel_id': self.tunnel_id,
            'src': self.src,
            'dst': self.dst,
            'bandwidth': self.bandwidth,
            'ero': self.ero,
            'status': self.status,
            'messages': self.messages
        }


class RouterInterfaceQueue:
    """Simulates egress link interface buffering with 8 DiffServ priority queues (EXP 0..7).
    Implements Strict Priority (SP) scheduling and tail-drop buffer limits under congestion.
    """
    def __init__(self, max_buffer=10):
        self.max_buffer = max_buffer
        self.queues = {i: [] for i in range(8)}
        self.dropped_packets = []

    @property
    def total_packets(self):
        return sum(len(q) for q in self.queues.values())

    def enqueue(self, packet):
        """Enqueue packet based on its EXP/TC value. If queue is full, lowest priority packet is dropped."""
        exp = getattr(packet, 'exp', 0) & 0x7
        if self.total_packets >= self.max_buffer:
            # Buffer full: drop packet with lower priority than incoming packet
            for p in range(exp):
                if self.queues[p]:
                    dropped = self.queues[p].pop(0)
                    self.dropped_packets.append({'packet': dropped, 'reason': f'Tail drop (preempted by EXP {exp})'})
                    self.queues[exp].append(packet)
                    return True, f'Enqueued EXP {exp} (preempted EXP {p})'
            # If current packet has lower or equal priority to all in queue and queue is full, drop it
            self.dropped_packets.append({'packet': packet, 'reason': f'Tail drop (buffer full, EXP {exp})'})
            return False, f'Dropped EXP {exp} (buffer full)'
        
        self.queues[exp].append(packet)
        return True, f'Enqueued EXP {exp}'

    def dequeue(self):
        """Strict Priority Scheduler: Always services higher EXP queues (7 down to 0) first."""
        for exp in range(7, -1, -1):
            if self.queues[exp]:
                return self.queues[exp].pop(0)
        return None


class Router:
    def __init__(self,name,prefix):
        self.name=name
        self.prefix=prefix
        self.routing_table={}
        self.nets={}
        self.vrfs={}         # vrf_name -> VRF instance
        self.vpn_labels={}   # inner_vpn_label -> {'vrf': str, 'interface': str, 'prefix': str}
        self.reset_labels()

    def create_vrf(self, name: str, rd: str, export_rt: list = None, import_rt: list = None):
        from .vpn import VRF
        v = VRF(name, rd, export_rt, import_rt)
        self.vrfs[v.name] = v
        return v
    def reset_labels(self):
        self.local_labels={}
        self.bindings={}
        self.lfib={}
        self.ftn={}
        self.next_label=FIRST_LABEL
    def allocate_label(self,fec,is_egress):
        if is_egress:
            self.local_labels[fec]=IMPLICIT_NULL
        else:
            self.local_labels[fec]=self.next_label
            self.next_label+=1
        return self.local_labels[fec]
    def lookup_ip(self,dst_ip):
        addr=ipaddress.ip_address(dst_ip)
        best=None
        best_len=-1
        for fec,entry in self.routing_table.items():
            net=self.nets.get(fec)
            if net is None:
                net=ipaddress.ip_network(fec)
                self.nets[fec]=net
            if addr in net and net.prefixlen>best_len:
                best=(fec,entry)
                best_len=net.prefixlen
        return best