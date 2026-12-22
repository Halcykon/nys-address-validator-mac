def jaro(s1, s2):
    if s1 == s2: return 1.0
    l1, l2 = len(s1), len(s2)
    if not l1 or not l2: return 0.0
    w = max(max(l1, l2)//2 - 1, 0)
    m1=[False]*l1; m2=[False]*l2; m=0
    for i,c in enumerate(s1):
        for j in range(max(0,i-w), min(l2,i+w+1)):
            if not m2[j] and s2[j]==c:
                m1[i]=m2[j]=True; m+=1; break
    if not m: return 0.0
    t=0; k=0
    for i in range(l1):
        if m1[i]:
            while not m2[k]: k+=1
            if s1[i]!=s2[k]: t+=1
            k+=1
    t//=2
    return (m/l1 + m/l2 + (m-t)/m)/3
def jw(s1,s2,p=0.1):
    j=jaro(s1,s2)
    if j>0.7:
        pre=0
        for a,b in zip(s1[:4],s2[:4]):
            if a==b: pre+=1
            else: break
        j+=pre*p*(1-j)
    return j
def lcs(a,b):
    prev=[0]*(len(b)+1)
    for x in a:
        cur=[0]
        for j,y in enumerate(b):
            cur.append(prev[j]+1 if x==y else max(prev[j+1],cur[j]))
        prev=cur
    return prev[-1]
def ratio(a,b):
    if not a and not b: return 1.0
    return 2*lcs(a,b)/(len(a)+len(b))
def lev(a,b):
    prev=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        cur=[i]
        for j,y in enumerate(b,1):
            cur.append(min(prev[j]+1,cur[j-1]+1,prev[j-1]+(x!=y)))
        prev=cur
    return prev[-1]
