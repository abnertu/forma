# Machine inputs and configuration modules composed through Forma.
{
  description = "A machine managed by Forma";
  inputs.forma.url = "@url@";
  outputs = { forma, ... }: forma.lib.mkFlake { modules = [ ./configuration.nix ]; };
}
