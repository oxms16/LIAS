"""Read-only evaluator of the actual checkpoint inference subgraph (not TF runtime)."""
import numpy as np


def evaluate(meta_path,reader,output_name,x):
    from tensorflow_checkpoint_reader.pb.tensorflow.core.protobuf import meta_graph_pb2
    graph=meta_graph_pb2.MetaGraphDef();graph.ParseFromString(meta_path.read_bytes())
    nodes={n.name:n for n in graph.graph_def.node}
    memo={}; operations=[];placeholders=[]
    def value(key):
        key=key.split(':')[0]
        if key in memo:return memo[key]
        node=nodes[key];op=node.op;operations.append(op)
        if op=='Placeholder':
            dims=[d.size for d in node.attr['shape'].shape.dim]
            if dims!=[-1,x.shape[1]]:raise ValueError(('Unexpected inference placeholder',key,dims))
            result=x;placeholders.append(key)
        elif op in ('Variable','VariableV2','VarHandleOp'):
            result=reader.get_tensor(key)
            if result is None:raise ValueError(('Missing actual checkpoint tensor',key))
        elif op in ('Identity','ReadVariableOp'):
            result=value(node.input[0])
        elif op=='MatMul':
            a,b=value(node.input[0]),value(node.input[1])
            if node.attr['transpose_a'].b:a=a.T
            if node.attr['transpose_b'].b:b=b.T
            result=a@b
        elif op in ('Add','AddV2','BiasAdd'):
            result=value(node.input[0])+value(node.input[1])
        elif op=='Relu':result=np.maximum(value(node.input[0]),0)
        elif op=='Softmax':
            result=value(node.input[0]);result=np.exp(result-result.max(axis=-1,keepdims=True));result=result/result.sum(axis=-1,keepdims=True)
        else:raise ValueError(('Unsupported real inference graph op',key,op))
        memo[key]=result
        return result
    result=value(output_name)
    return result,dict(input_tensors=placeholders,visited_operations=operations,
                       verifier='actual_MetaGraphDef_subgraph_evaluator_not_TensorFlow_execution')
