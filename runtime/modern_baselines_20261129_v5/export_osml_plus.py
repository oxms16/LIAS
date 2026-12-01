"""Restore actual OSML+ checkpoints, compare graph inference and export NumPy weights.

Run in the isolated local TensorFlow environment. No benchmark/OS imports.
"""
import ast
import hashlib
import json
import os
from pathlib import Path
os.environ.setdefault('CUDA_VISIBLE_DEVICES','-1')
os.environ.setdefault('TF_CPP_MIN_LOG_LEVEL','2')
import numpy as np
try:
    import tensorflow as tf
except ImportError:
    tf=None

ROOT=Path(__file__).resolve().parent
SOURCE=ROOT/'upstream/AI4System-OSML/OSML+_on_server_with_Intel_Xeon_E5_2697_v4'
OUTPUT=ROOT/'osml_plus_models'


def configuration():
    tree=ast.parse((SOURCE/'configs.py').read_text())
    wanted={'ACTION_SPACE','A_FEATURES','B_FEATURES','C_FEATURES','MAX_VAL','MIN_VAL',
            'HISTORY_LEN','SCHEDULING_INTERVAL','PERF_INTERVAL','LATENCY_INTERVAL'}
    body=[]
    for node in tree.body:
        if isinstance(node,ast.FunctionDef) and node.name=='init':
            for statement in node.body:
                if isinstance(statement,ast.Assign) and any(isinstance(t,ast.Name) and t.id in wanted for t in statement.targets):
                    body.append(statement)
    env={}
    exec(compile(ast.Module(body=body,type_ignores=[]),str(SOURCE/'configs.py'),'exec'),env)
    return {k:env[k] for k in wanted}


def forward(x,weights,actor=False):
    x=np.asarray(x,dtype=np.float32)
    for i,(w,b) in enumerate(weights):
        x=x@w+b
        if not actor and i<3:x=np.maximum(x,0)
    if actor:
        x=np.exp(x-x.max(axis=1,keepdims=True));x=x/x.sum(axis=1,keepdims=True)
    return x


def input_ancestor(output,width):
    pending=[output.op];seen=set()
    while pending:
        op=pending.pop(0)
        if op.name in seen:continue
        seen.add(op.name)
        if op.type=='Placeholder' and op.outputs[0].shape.as_list()==[None,width]:
            return op.outputs[0]
        pending.extend(t.op for t in op.inputs)
    raise RuntimeError('Model input not found in actual graph ancestry')


def export_one(name,prefix):
    if tf is not None:
        reader=tf.train.load_checkpoint(str(prefix))
    else:
        from checkpoint_reader_compat import reader_class
        reader=reader_class()(os.fsencode(str(prefix)))
    shapes=reader.get_variable_to_shape_map()
    actor=name=='C'
    if actor:
        names=['Variable' if i==0 else f'Variable_{i}' for i in range(8)]
        weights=[(reader.get_tensor(names[i]),reader.get_tensor(names[i+1])) for i in range(0,8,2)]
        output_name='Softmax:0'
    else:
        names=[]
        for i in range(4):
            base='dense' if i==0 else f'dense_{i}'
            names.extend([base+'/kernel',base+'/bias'])
        weights=[(reader.get_tensor(names[i]),reader.get_tensor(names[i+1])) for i in range(0,8,2)]
        output_name='dense_3/BiasAdd:0'
    width=int(weights[0][0].shape[0])
    x=np.random.RandomState(7721).uniform(0.,1.,size=(64,width)).astype(np.float32)
    if tf is not None:
        tf.compat.v1.disable_eager_execution()
        graph=tf.Graph()
        with graph.as_default():
            saver=tf.compat.v1.train.import_meta_graph(str(prefix)+'.meta',clear_devices=True)
        with tf.compat.v1.Session(graph=graph,config=tf.compat.v1.ConfigProto(device_count={'GPU':0},intra_op_parallelism_threads=1,inter_op_parallelism_threads=1)) as session:
            saver.restore(session,str(prefix))
            output=graph.get_tensor_by_name(output_name)
            input_tensor=input_ancestor(output,width)
            expected=session.run(output,feed_dict={input_tensor:x})
        verification=dict(input_tensors=[input_tensor.name],verifier='actual_TensorFlow_MetaGraph_execution')
    else:
        from checkpoint_graph import evaluate
        expected,verification=evaluate(Path(str(prefix)+'.meta'),reader,output_name,x)
    actual=forward(x,weights,actor)
    delta=float(np.max(np.abs(actual-expected)))
    if not np.allclose(actual,expected,rtol=2e-4,atol=2e-4):
        raise AssertionError((name,'actual graph/NumPy mismatch',delta))
    import torch
    reference=torch.tensor(x)
    for i,(w,b) in enumerate(weights):
        reference=reference@torch.tensor(np.array(w))+torch.tensor(np.array(b))
        if not actor and i<3:reference=torch.relu(reference)
    if actor:reference=torch.softmax(reference,dim=-1)
    torch_delta=float(np.max(np.abs(reference.numpy()-actual)))
    assert np.allclose(reference.numpy(),actual,rtol=2e-4,atol=2e-4),('Torch CPU/NumPy mismatch',torch_delta)
    data={}
    for i,(w,b) in enumerate(weights):data[f'w{i}']=w;data[f'b{i}']=b
    np.savez(OUTPUT/f'{name}.npz',**data)
    sources={p.relative_to(SOURCE).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
             for p in prefix.parent.iterdir() if p.name.startswith(prefix.name+'.')}
    return dict(checkpoint=str(prefix.relative_to(SOURCE)),source_sha256=sources,
        variables=names,layer_shapes=[list(w.shape) for w,b in weights],verification=verification,
        output_tensor=output_name,reference_graph_max_absolute_error=delta,Torch_CPU_max_absolute_error=torch_delta,verification_rows=len(x),
        runtime='numpy_float32',training=False,actual_weights_restored=True)


def main():
    OUTPUT.mkdir(exist_ok=True)
    config=configuration()
    manifest=dict(upstream='https://github.com/Sys-Inventor-Lab/AI4System-OSML',
        commit='bd0eaa480a6a8bb67100f479dbd612fd5d0ce189',variant=SOURCE.name,
        TensorFlow_version=tf.__version__ if tf is not None else None,models={},configuration=config)
    for name,relative in [('A','Model_A/Model_A.ckpt'),('B','Model_B/Model_B.ckpt'),('C','Model_C/DDPG/DDPG')]:
        manifest['models'][name]=export_one(name,SOURCE/'models/checkpoints'/relative)
    manifest['export_sha256']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in OUTPUT.glob('*.npz')}
    (OUTPUT/'identity.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v['reference_graph_max_absolute_error'] for k,v in manifest['models'].items()}))


if __name__=='__main__':main()
