# -*- coding: utf-8 -*-

from odoo import models, fields, api
import xmlrpc.client

class ResPartner(models.Model):
    _inherit = 'res.partner'
    old_id = fields.Integer(string="Antiguo id", copy=False, readonly=True)

    def get_contacts(self):
        """Obtener contactos de Odoo 15 que no han sido creados en esta base de datos"""
        try:
            # Contactos ya creados y obtenidos de la versión 15 
            contacts_already_created = self.env['res.partner'].search([('old_id', '!=', False)]).mapped('old_id')
            
            # Obtener conexión
            company = self.env.company
            if not company.link or not company.username or not company.password or not company.db:
                raise models.ValidationError("Complete los datos de conexión primero")
            
            # Formatear URL
            link = company.link
            if not link.startswith(('http://', 'https://')):
                link = 'http://' + link
            
            # Autenticar
            common = xmlrpc.client.ServerProxy('{}/xmlrpc/2/common'.format(link))
            uid = common.authenticate(company.db, company.username, company.password, {})
            
            if not uid:
                raise models.ValidationError("Error de autenticación")
            
            # Crear conexión a objetos
            models = xmlrpc.client.ServerProxy('{}/xmlrpc/2/object'.format(link))
            
            # Buscar contactos que NO están en contacts_already_created
            domain = [('id', 'not in', contacts_already_created)] if contacts_already_created else []
            
            contacts_v15 = models.execute_kw(
                company.db, uid, company.password,
                'res.partner', 'search_read',
                [domain], 
                {'fields': ['id', 'name', 'email', 'phone', 'function', 'vat', 'mobile', 'company_type', 'street', 'city', 'state_id', 'country_id', 'parent_id']}
            )
            
            for contact_v15 in contacts_v15:
                print(contact_v15, "\n")
                
                # Buscar country
                if contact_v15['country_id']:
                    country_id = self.env['res.country'].search([('name', '=', contact_v15['country_id'][1])])
                else:
                    country_id = False
                
                # Buscar state
                if contact_v15['state_id']:
                    state_id = self.env['res.country.state'].search([('name', '=', contact_v15['state_id'][1])])
                else:
                    state_id = False
                
                # Buscar parent
                if contact_v15['parent_id']:
                    parent_id = self.env['res.partner'].search([('old_id', '=', contact_v15['parent_id'][0])])
                else:
                    parent_id = False
                
                # Preparar datos para crear el partner
                partner_vals = {
                    'name': contact_v15['name'],
                    'email': contact_v15['email'] or False,
                    'old_id': contact_v15['id'],
                    'phone': contact_v15['phone'] or False,
                    'function': contact_v15['function'] or False,
                    'mobile': contact_v15['mobile'] or False,
                    'company_type': contact_v15['company_type'],
                    'street': contact_v15['street'] or False,
                    'city': contact_v15['city'] or False,
                    'country_id': country_id.id if country_id else False,
                    'state_id': state_id.id if state_id else False,
                    'parent_id': parent_id.id if parent_id else False,
                }
                
                # Manejar el campo vat (NIT) - validar formato
                vat_value = contact_v15['vat']
                if vat_value:
                    # Limpiar y validar el VAT
                    vat_cleaned = vat_value.strip().upper()
                    
                    # Si es "C/F" o formato inválido, no incluir el campo vat
                    if vat_cleaned in ['C/F', 'C/F', 'N/A', 'NA', '']:
                        # No incluir el campo vat para evitar validación
                        pass
                    else:
                        # Intentar formatear correctamente si es posible
                        # Para Guatemala, el formato esperado es GT123456789
                        if not vat_cleaned.startswith('GT') and vat_cleaned.isdigit():
                            vat_cleaned = 'GT' + vat_cleaned
                        partner_vals['vat'] = vat_cleaned
                
                try:
                    new_partner = self.env['res.partner'].create(partner_vals)
                    print("new_partner", new_partner)
                    self.env.cr.commit()
                    
                except Exception as create_error:
                    print(f"Error creando partner {contact_v15['name']}: {str(create_error)}")
                    
                    # Intentar sin el campo vat si fue el problema
                    if 'vat' in partner_vals:
                        print("Intentando sin campo vat...")
                        del partner_vals['vat']
                        try:
                            new_partner = self.env['res.partner'].create(partner_vals)
                            print("new_partner (sin vat)", new_partner)
                            self.env.cr.commit()
                        except Exception as second_error:
                            print(f"Error persistente creando partner {contact_v15['name']}: {str(second_error)}")
                            continue  # Continuar con el siguiente contacto

            return len(contacts_v15)  # Retornar cantidad procesada
            
        except Exception as e:
            raise models.ValidationError(f"Error al obtener contactos: {str(e)}")