"""Synthetic examples only: estimates plans without calling models or databases."""
import json
from dataclasses import asdict, replace
from app.core.document_chat import ModelLimits
from app.core.document_hierarchy import HierarchyConfig
from app.services.documents.hierarchical_document_service import plan_hierarchy

limits=ModelLimits(32768,2048,60)
for size,cap in ((40000,120000),(95000,120000),(95000,180000)):
    config=replace(HierarchyConfig(),input_units=cap)
    text=('Paragraph with conditions, numbers 7 and exceptions.\n\n' * (size//53+1))[:size]
    plan=plan_hierarchy(text,'Summarize conditions and exceptions',[],'generic.md',limits,config)
    admitted=plan.calls+1<=config.calls and plan.input_units+1000<=cap and plan.output_tokens+256<=config.output_tokens
    print(json.dumps({'characters':len(text),'input_cap':cap,'groups':len(plan.ranges),
        'merge_widths':plan.merge_widths,'calls_including_router':plan.calls+1,
        'hierarchy_input_units_upper_bound':plan.input_units,
        'hierarchy_output_tokens_reserved':plan.output_tokens,
        'admitted_with_1000_router_input_units':admitted}))
