# Completed VLM continuation hotfix

Completed candidate adapters now seed a fresh LLaMA-Factory LoRA run with a separate output directory, exact prior training/held-out samples, verified adapter SHA, project ownership, matching template and official base model. Optimizer state is not resumed from a completed run. Previous champion remains unchanged. The new model is never automatically merged or promoted. Ten focused tests passed. Actual live GPU continuation still requires a backend restart and acceptance.
