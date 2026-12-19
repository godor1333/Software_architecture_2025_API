"""Implicit-feedback ALS, with a popularity strategy and optional implicit backend."""
from collections import defaultdict
import numpy as np

def strength(e):
    return min(1.0, max(0.0, e['listened_sec']/e['duration_sec']))

def fit_numpy(matrix, factors=16, iterations=12, regularization=.3, alpha=20, seed=42):
    # Hu, Koren, Volinsky weighted implicit feedback objective.
    rng = np.random.default_rng(seed)
    p = (matrix > 0).astype(float)
    c = 1 + alpha * matrix
    Y = rng.normal(0,.1,(matrix.shape[1],factors))
    X = rng.normal(0,.1,(matrix.shape[0],factors))
    eye = np.eye(factors)*regularization
    losses = []
    def solve(P,C,other):
        return np.stack([np.linalg.solve(other.T @ (ci[:,None]*other)+eye, other.T@(ci*pi)) for pi,ci in zip(P,C)])
    for _ in range(iterations):
        X = solve(p,c,Y)
        Y = solve(p.T,c.T,X)
        losses.append(float(np.sum(c*(p-X@Y.T)**2)+regularization*(np.sum(X**2)+np.sum(Y**2))))
    return X,Y,losses

class PopularityStrategy:
    def fit(self, matrix):
        self.popular = matrix.sum(0)
        return self
    def scores(self, user_index):
        return self.popular.copy()

class ALSStrategy:
    def __init__(self, backend='numpy'):
        self.backend=backend
        self.losses=[]
    def fit(self,matrix):
        if self.backend == 'implicit':
            from implicit.als import AlternatingLeastSquares
            from scipy.sparse import csr_matrix
            model=AlternatingLeastSquares(factors=16,regularization=.3,alpha=20,iterations=12,random_state=42,num_threads=2)
            model.fit(csr_matrix(matrix,dtype=np.float32),show_progress=False)
            self.X,self.Y=model.user_factors,model.item_factors
        elif self.backend=='numpy':
            self.X,self.Y,self.losses=fit_numpy(matrix)
        else:
            raise ValueError('Unknown model backend')
        return self
    def scores(self,user_index):
        return self.X[user_index]@self.Y.T

class StrategyFactory:
    @staticmethod
    def create(name,backend='numpy'):
        if name=='popularity': return PopularityStrategy()
        if name=='als': return ALSStrategy(backend)
        raise ValueError('Unknown strategy')

class Recommender:
    def __init__(self,tracks,events,backend='numpy',strategy='als'):
        self.tracks=sorted(tracks,key=lambda x:x['track_id'])
        self.items={t['track_id']:i for i,t in enumerate(self.tracks)}
        self.users={u:i for i,u in enumerate(sorted(set(e['user_id'] for e in events)))}
        self.matrix=np.zeros((len(self.users),len(self.tracks)))
        self.seen=defaultdict(set)
        for e in events:
            if e['track_id'] not in self.items: continue
            j=self.items[e['track_id']]
            self.seen[e['user_id']].add(j)
            s=strength(e)
            if s>=.3: self.matrix[self.users[e['user_id']],j]+=s
        self.baseline=PopularityStrategy().fit(self.matrix)
        self.model=StrategyFactory.create(strategy,backend)
        if self.users and self.matrix.size:
            self.model.fit(self.matrix)
        self.strategy=strategy
    def recommend(self,user_id,k=10,algorithm='als'):
        ui=self.users.get(user_id)
        use_pop=algorithm=='popularity' or ui is None or not self.matrix[ui].any()
        scores=self.baseline.scores(ui) if use_pop else self.model.scores(ui)
        ranked=sorted((i for i in range(len(self.tracks)) if i not in self.seen[user_id]),key=lambda i:(-float(scores[i]),self.tracks[i]['track_id']))
        return [dict(self.tracks[i],score=round(float(scores[i]),6),rank=r+1) for r,i in enumerate(ranked[:k])]
