"""Inference-only NumPy reconstruction of the frozen four-class libsvm RBF model."""
from pathlib import Path
import numpy as np


class FrozenSVM:
    def __init__(self,path=None):
        with np.load(path or Path(__file__).with_name('svm_arrays.npz'),allow_pickle=False) as z:
            self.a={k:z[k].copy() for k in z.files}
        a=self.a
        assert a['classes'].tolist()==[0,1,2,3] and a['mean'].shape==a['scale'].shape==(10,)
        assert a['support'].shape[1]==10 and a['dual'].shape==(3,len(a['support']))
        self.starts=np.r_[0,np.cumsum(a['n_support'])]

    def infer(self,x):
        a=self.a;x=np.asarray(x,dtype=np.float64)
        assert x.ndim==2 and x.shape[1]==10 and np.isfinite(x).all()
        x=(x-a['mean'])/a['scale']
        # Direct pairwise differences avoid subtracting nearly equal squared norms.
        kernels=np.exp(-float(a['gamma'])*np.sum((x[:,None,:]-a['support'][None,:,:])**2,axis=2))
        votes=np.zeros((len(x),4),dtype=np.int64);decision=np.empty((len(x),6));pair=0
        for i in range(4):
            for j in range(i+1,4):
                si,ei=self.starts[i:i+2];sj,ej=self.starts[j:j+2]
                value=kernels[:,si:ei]@a['dual'][j-1,si:ei]+kernels[:,sj:ej]@a['dual'][i,sj:ej]+a['intercept'][pair]
                decision[:,pair]=value
                votes[:,i]+=(value>0);votes[:,j]+=(value<=0);pair+=1
        return a['classes'][votes.argmax(axis=1)],decision,votes

    def predict(self,x):return self.infer(x)[0]
