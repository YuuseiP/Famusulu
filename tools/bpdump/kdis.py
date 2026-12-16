import json,sys,re
def short(o):
    if isinstance(o,dict):
        n=o.get('ObjectName','?'); m=re.match(r"[^']*'(.*)'",n); return m.group(1) if m else n
    return str(o)
def var(v):
    p=v.get('Variable',{})
    if isinstance(p,dict):
        if 'Property' in p: return p['Property'].get('Name','?')
        if 'New' in p: 
            path=p['New'].get('Path',[]); return '.'.join(str(x) for x in path) if path else '?'
    return str(p)
def E(x):
    if x is None: return 'null'
    if not isinstance(x,dict): return str(x)
    t=x.get('Token','')[3:]
    if t in ('LocalVariable','LocalOutVariable','DefaultVariable','ClassSparseDataVariable'): return var(x)
    if t=='InstanceVariable': return 'self.'+var(x)
    if t in ('IntConst','FloatConst','DoubleConst','ByteConst','Int64Const','UInt64Const','SkipOffsetConst','IntConstByte'): return str(x.get('Value'))
    if t=='NameConst': return 'N"%s"'%x.get('Value')
    if t=='StringConst' or t=='UnicodeStringConst': return '"%s"'%x.get('Value')
    if t=='TextConst': return 'T"%s"'%json.dumps(x.get('Value'),ensure_ascii=False)[:80]
    if t=='ObjectConst': return '<'+short(x.get('Value'))+'>'
    if t in ('True','False','Self','NoObject','Nothing','IntZero','IntOne','NoInterface'): return t
    if t=='Cast': return 'cast(%s)'%E(x.get('Target'))
    if t in ('DynamicCast','MetaCast','ObjToInterfaceCast','CrossInterfaceCast','InterfaceToObjCast'): return '%s<%s>(%s)'%(t,short(x.get('ClassPtr')),E(x.get('Target')))
    if t in ('CallMath','FinalFunction','LocalFinalFunction'):
        f=x.get('Function'); fn=short(f) if isinstance(f,dict) else str(f)
        return '%s(%s)'%(fn,', '.join(E(p) for p in x.get('Parameters',[])))
    if t in ('VirtualFunction','LocalVirtualFunction'):
        return '%s(%s)'%(x.get('Function'),', '.join(E(p) for p in x.get('Parameters',[])))
    if t in ('Context','Context_FailSilent','ClassContext','InterfaceContext'):
        return '%s.%s'%(E(x.get('ObjectExpression')),E(x.get('ContextExpression')))
    if t in ('Let','LetBool','LetObj','LetWeakObjPtr','LetDelegate','LetMulticastDelegate','LetValueOnPersistentFrame'):
        dst=x.get('Variable') or x.get('DestinationProperty')
        d= E(dst) if isinstance(dst,dict) and 'Token' in dst else (dst.get('Property',{}).get('Name') if isinstance(dst,dict) else str(dst))
        return '%s = %s'%(d,E(x.get('Expression') or x.get('AssignmentExpression')))
    if t=='StructMemberContext': return '%s.%s'%(E(x.get('StructExpression')),(x.get('Property') or {}).get('Property',{}).get('Name','?') if isinstance(x.get('Property'),dict) else x.get('Property'))
    if t=='StructConst': return '%s{%s}'%(short(x.get('Struct')),', '.join(E(p) for p in x.get('Properties',[])))
    if t=='ArrayConst' or t=='SetArray': return '[%s]'%', '.join(E(p) for p in (x.get('Elements') or x.get('Values') or []))
    if t=='JumpIfNot': return 'if not (%s) goto %s'%(E(x.get('BooleanExpression')),x.get('CodeOffset'))
    if t=='Jump': return 'goto %s'%x.get('CodeOffset')
    if t=='PushExecutionFlow': return 'push_flow %s'%x.get('PushingAddress')
    if t=='PopExecutionFlow': return 'pop_flow'
    if t=='PopExecutionFlowIfNot': return 'pop_flow_if_not (%s)'%E(x.get('BooleanExpression'))
    if t=='ComputedJump': return 'goto [%s]'%E(x.get('CodeOffsetExpression'))
    if t=='Return': return 'return %s'%E(x.get('Expression'))
    if t=='EndOfScript': return 'END'
    if t=='BindDelegate': return 'bind %s = %s.%s'%(E(x.get('Delegate')),E(x.get('ObjectTerm')),x.get('FunctionName'))
    if t in ('AddMulticastDelegate','RemoveMulticastDelegate','ClearMulticastDelegate'): return '%s %s += %s'%(t,E(x.get('Delegate')),E(x.get('DelegateToAdd')))
    if t=='CallMulticastDelegate': return 'broadcast %s(%s)'%(E(x.get('Delegate')),', '.join(E(p) for p in x.get('Parameters',[])))
    if t=='InstanceDelegate': return 'delegate(%s)'%x.get('FunctionName')
    if t=='SwitchValue': return 'switch(%s){%s}default %s'%(E(x.get('IndexTerm')),'; '.join('%s:%s'%(E(c.get('CaseIndexValueTerm')),E(c.get('CaseTerm'))) for c in x.get('Cases',[])),E(x.get('DefaultTerm')))
    if t=='ArrayGetByRef': return '%s[%s]'%(E(x.get('ArrayVariable')),E(x.get('ArrayIndex')))
    if t=='VectorConst' or t=='Vector3fConst' or t=='RotationConst' or t=='TransformConst': return t+str(x.get('Value'))
    if t=='SoftObjectConst': return 'soft<%s>'%E(x.get('Value'))
    if t=='FieldPathConst': return 'field<%s>'%x.get('Value')
    if t=='Tracepoint' or t=='WireTracepoint' or t=='InstrumentationEvent': return None
    return t+':'+json.dumps({k:v for k,v in x.items() if k!='Token'},ensure_ascii=False)[:200]
d=json.load(open(sys.argv[1],encoding='utf-8-sig'))
only=sys.argv[2:] 
for o in d:
    if 'ScriptBytecode' not in o: continue
    if only and o['Name'] not in only: continue
    print('=== function', o['Name'], o.get('FunctionFlags',''))
    for st in o['ScriptBytecode']:
        s=E(st)
        if s is None: continue
        print('  %5s  %s'%(st.get('StatementIndex',''),s))
